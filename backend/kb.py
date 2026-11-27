"""
Knowledge-base layer of the Pizza knowledge application (starter code).

All knowledge lives in an rdflib ``Graph``. The graph is the union of

* the ontology you built in Protégé in Part 1 (``data/pizza_tutorial.rdf``),
  which is never modified, and
* the knowledge added through the API, which is kept in a second graph
  (``self.added``) and saved as Turtle to ``data/added_knowledge.ttl``.

Retrieval is done with SPARQL. Storing is done by building new triples and
adding them to both graphs.
"""

from __future__ import annotations

import re
import threading
from decimal import Decimal
from pathlib import Path

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS, XSD
from rdflib.plugins.sparql import prepareQuery

# Local names of new entities must look like the ones in the ontology,
# e.g. "MargheritaPizza3" or "BasilTopping".
NAME_RE = re.compile(r"[A-Z][A-Za-z0-9_]*")

MAX_SPARQL_ROWS = 1000
SPARQL_PARSE_LOCK = threading.Lock()

# The category is the named ancestor immediately below PizzaTopping.
TOPPING_CATEGORY_PATTERN = """
    ?topping rdfs:subClassOf* ?category .
    ?category rdfs:subClassOf pizza:PizzaTopping .
    FILTER(isIRI(?category))
"""

# Toppings are required by OWL restrictions on the type or its superclasses.
TYPE_TOPPING_PATTERN = """
    ?type rdfs:subClassOf+ ?restriction .
    ?restriction owl:onProperty pizza:hasTopping ; owl:someValuesFrom ?topping .
    FILTER(isIRI(?topping))
"""

# Match an individual to its named pizza type and read calories if present.
PIZZA_PATTERN = """
    ?pizza a ?type .
    ?type rdfs:subClassOf+ pizza:NamedPizza .
    FILTER(isIRI(?pizza) && isIRI(?type))
    OPTIONAL { ?pizza pizza:hasCaloricContent ?calories }
"""


# --------------------------------------------------------------------------- #
# Errors. The Flask app turns these into JSON error responses.
# --------------------------------------------------------------------------- #
class KBError(Exception):
    # Base error with an HTTP status used by the Flask API.
    status = 400


class InvalidInput(KBError):
    # The submitted parameters or values are invalid.
    status = 400


class Forbidden(KBError):
    # The requested operation is disallowed.
    status = 403


class NotFound(KBError):
    # The requested entity does not exist in the graph.
    status = 404


class Conflict(KBError):
    # The name is already used in the graph.
    status = 409


class OntologyError(RuntimeError):
    """The ontology file is missing or cannot be used by the application."""


# Names from the Protégé pizza tutorial that the application relies on.
REQUIRED_VOCABULARY = {
    "Pizza": OWL.Class,
    "NamedPizza": OWL.Class,
    "PizzaTopping": OWL.Class,
    "hasTopping": OWL.ObjectProperty,
}
# Only some features need these; the application starts without them.
RECOMMENDED_VOCABULARY = {
    "PizzaBase": OWL.Class,
    "CheeseTopping": OWL.Class,
    "VegetableTopping": OWL.Class,
    "Spiciness": OWL.Class,
    "hasBase": OWL.ObjectProperty,
    "hasSpiciness": OWL.ObjectProperty,
    "hasCaloricContent": OWL.DatatypeProperty,
}


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def split_camel(name: str) -> str:
    """'AmericanaHotPizza1' -> 'Americana Hot Pizza 1'."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=[0-9])",
                  " ", name).replace("_", " ")


def to_python(literal: Literal):
    """Convert an rdflib Literal into a JSON-friendly Python value."""
    value = literal.toPython()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (int, float, bool, str)):
        return value
    return str(literal)


class KnowledgeBase:
    # Loads, queries, and updates the pizza knowledge graph.

    def __init__(self, ontology_path: str | Path, store_path: str | Path):
        # Start with the Part 1 ontology and reload any saved user additions.
        self.ontology_path = Path(ontology_path)
        self.store_path = Path(store_path)
        self.lock = threading.RLock()

        self.graph = Graph()   # everything: ontology + added knowledge
        self.added = Graph()   # only knowledge added through the API
        self._load_ontology()

        self.ns = Namespace(self._detect_namespace())
        self.prefixes = {"pizza": self.ns, "owl": OWL, "rdf": RDF, "rdfs": RDFS, "xsd": XSD}
        for g in (self.graph, self.added):
            for prefix, namespace in self.prefixes.items():
                g.bind(prefix, namespace, override=True, replace=True)
        self.warnings = self._check_vocabulary()

        if self.store_path.exists():
            self.added.parse(self.store_path, format="turtle")
            self.graph += self.added

    # ------------------------------------------------------------------ #
    # Helpers (given)
    # ------------------------------------------------------------------ #
    def _load_ontology(self) -> None:
        """Parse the ontology from Part 1, with helpful errors."""
        if not self.ontology_path.exists():
            raise OntologyError(
                f"Ontology file not found: {self.ontology_path}\n"
                "Save the pizza ontology you built in Part 1 there: in Protégé, use "
                "File > Save as..., choose 'RDF/XML Syntax' and name the file pizza_tutorial.rdf."
            )
        try:
            self.graph.parse(self.ontology_path)
        except Exception as error:
            raise OntologyError(
                f"Could not read {self.ontology_path}: {error}\n"
                "Save the ontology in Protégé with 'RDF/XML Syntax' (or Turtle), "
                "not OWL/XML, Manchester or functional syntax."
            ) from None

    def _detect_namespace(self) -> str:
        """The namespace of the pizza ontology, e.g.
        'http://www.semanticweb.org/<user>/ontologies/2025/10/PizzaTutorial#'.

        Protégé gives every ontology its own namespace, so it is read from the
        file (from the IRI of the class Pizza) instead of being hard-coded."""
        for cls in sorted(self.graph.subjects(RDF.type, OWL.Class), key=str):
            iri = str(cls)
            if isinstance(cls, URIRef) and iri.endswith(("#Pizza", "/Pizza")):
                return iri[: -len("Pizza")]
        raise OntologyError(
            f"No class called 'Pizza' found in {self.ontology_path}. Is this the pizza "
            "ontology from Part 1, saved in Protégé with 'RDF/XML Syntax'?"
        )

    def _check_vocabulary(self) -> list[str]:
        """Check that the ontology uses the names from the Protégé pizza tutorial.

        Raises OntologyError if something the application cannot work without is
        missing, and returns warnings for things only some features need."""
        def missing(vocabulary):
            # Find names that lack the expected RDF declaration.
            return [f"{name} ({self.short(kind)})" for name, kind in vocabulary.items()
                    if (self.iri(name), RDF.type, kind) not in self.graph]

        required = missing(REQUIRED_VOCABULARY)
        if required:
            raise OntologyError(
                f"{self.ontology_path} does not define: {', '.join(required)}.\n"
                "The application expects the class and property names of the Protégé pizza tutorial."
            )
        warnings = [f"The ontology does not define {item}; some features will not work."
                    for item in missing(RECOMMENDED_VOCABULARY)]
        if not self.ask("ASK { ?pizza a ?type . ?type rdfs:subClassOf+ pizza:NamedPizza }"):
            warnings.append("The ontology has no pizza individuals (e.g. MargheritaPizza1) yet.")
        return warnings

    def iri(self, name: str) -> URIRef:
        """Local name -> IRI in the pizza namespace."""
        return self.ns[name]

    def local(self, term) -> str | None:
        """IRI in the pizza namespace -> local name ('MargheritaPizza')."""
        if term is None:
            return None
        text = str(term)
        return text[len(str(self.ns)):] if text.startswith(str(self.ns)) else text

    def label(self, term) -> str | None:
        """rdfs:label of a term, or a readable version of its local name."""
        if term is None:
            return None
        label = self.graph.value(term, RDFS.label)
        return str(label) if label is not None else split_camel(self.local(term))

    def short(self, term) -> str:
        """Prefixed name, e.g. 'pizza:MargheritaPizza' or 'rdfs:subClassOf'."""
        return term.n3(self.graph.namespace_manager)

    def query(self, sparql: str, **bindings):
        """Run a SPARQL query with the standard prefixes.

        Keyword arguments are bound to SPARQL variables, so user input never
        has to be pasted into the query string:
            kb.query("SELECT ?x WHERE { ?x a ?type }", type=kb.iri("MargheritaPizza"))
        """
        # RDFLib shares one parser across the server's request threads.
        with SPARQL_PARSE_LOCK:
            query = prepareQuery(sparql, initNs=self.prefixes)
        return self.graph.query(query, initBindings=bindings)

    def ask(self, sparql: str, **bindings) -> bool:
        # Return the yes-or-no answer from a SPARQL ASK query.
        return bool(self.query(sparql, **bindings).askAnswer)

    def exists(self, name: str) -> bool:
        """Is the local name already used anywhere in the graph?"""
        term = self.iri(name)
        return any(pattern in self.graph for pattern in (
            (term, None, None), (None, term, None), (None, None, term),
        ))

    def is_subclass_of(self, cls: URIRef, ancestor: URIRef, strict: bool = True) -> bool:
        # Follow subclass links and allow the class itself in non-strict mode.
        path = "rdfs:subClassOf+" if strict else "rdfs:subClassOf*"
        return self.ask(f"ASK {{ ?cls {path} ?ancestor }}", cls=cls, ancestor=ancestor)

    def _check_new_name(self, name, what: str) -> URIRef:
        # Validate the name and return its IRI if the graph has not used it.
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            raise InvalidInput(
                f"Invalid {what} name {name!r}: use letters, digits or underscores, "
                "starting with a capital letter (e.g. 'MargheritaPizza3')."
            )
        if self.exists(name):
            raise Conflict(f"{name!r} already exists in the knowledge base.")
        return self.iri(name)

    def _check_class(self, name, ancestor: str, what: str) -> URIRef:
        """Check that `name` is a class below `ancestor` (e.g. a PizzaTopping)."""
        if not isinstance(name, str) or not NAME_RE.fullmatch(name):
            raise InvalidInput(f"Invalid {what}: {name!r}.")
        cls = self.iri(name)
        if not self.is_subclass_of(cls, self.iri(ancestor)):
            raise InvalidInput(f"Unknown {what} {name!r}: it is not a subclass of {ancestor}.")
        return cls

    def _commit(self, new: Graph) -> None:
        """Save the updated store before publishing the new triples to readers."""
        with self.lock:
            # Build new graphs so a failed save leaves the active graphs intact.
            added = self.added + new
            graph = self.graph + new
            self.save(added)
            self.added = added
            self.graph = graph

    def save(self, graph: Graph | None = None) -> None:
        """Write the added knowledge to the store file (Turtle)."""
        with self.lock:
            if graph is None:
                graph = self.added
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.store_path.with_suffix(self.store_path.suffix + ".tmp")
            # Replace the store only after the temporary Turtle file is complete.
            try:
                graph.serialize(destination=tmp, format="turtle")
                tmp.replace(self.store_path)
            finally:
                tmp.unlink(missing_ok=True)

    # ------------------------------------------------------------------ #
    # Part A: retrieving knowledge (bases() and spiciness_levels() are given as examples)
    # ------------------------------------------------------------------ #
    def toppings(self) -> list[dict]:
        """List topping classes with their named parent, category and spiciness."""
        rows = self.query(f"""
            SELECT DISTINCT ?topping ?parent ?category ?spiciness WHERE {{
                ?topping rdfs:subClassOf ?parent .
                ?parent rdfs:subClassOf* pizza:PizzaTopping .
                FILTER(isIRI(?topping) && isIRI(?parent) && ?topping != pizza:PizzaTopping)
                {TOPPING_CATEGORY_PATTERN}
                FILTER(
                    (?parent = pizza:PizzaTopping && ?category = ?topping) ||
                    EXISTS {{ ?parent rdfs:subClassOf* ?category }}
                )
                OPTIONAL {{
                    ?topping rdfs:subClassOf ?restriction .
                    ?restriction owl:onProperty pizza:hasSpiciness ; owl:hasValue ?spiciness .
                }}
            }}
            ORDER BY ?category ?parent ?spiciness
        """)
        # Several rows can describe the same topping, so keep one entry per name.
        toppings = {}
        for row in rows:
            name = self.local(row.topping)
            if name not in toppings:
                toppings[name] = {
                    "name": name,
                    "label": self.label(row.topping),
                    "parent": self.local(row.parent),
                    "category": self.local(row.category),
                    "spiciness": self.local(row.spiciness),
                }
        return [toppings[name] for name in sorted(toppings)]

    def bases(self) -> list[dict]:
        # List classes below PizzaBase, including indirect subclasses.
        rows = self.query("SELECT DISTINCT ?base WHERE { ?base rdfs:subClassOf+ pizza:PizzaBase }")
        return sorted(({"name": self.local(r.base), "label": self.label(r.base)} for r in rows),
                      key=lambda b: b["name"])

    def spiciness_levels(self) -> list[dict]:
        # Read spiciness values from the OWL list or from typed individuals.
        rows = self.query("""
            SELECT DISTINCT ?level WHERE {
                { pizza:Spiciness owl:equivalentClass/owl:oneOf/rdf:rest*/rdf:first ?level }
                UNION
                { ?level a pizza:Spiciness }
            }
        """)
        return sorted(({"name": self.local(r.level), "label": self.label(r.level)} for r in rows),
                      key=lambda s: s["name"])

    def pizza_types(self) -> list[dict]:
        """List named pizza types, their required toppings and their closure status."""
        # A hasTopping restriction with allValuesFrom marks the type as closed.
        rows = self.query(f"""
            SELECT DISTINCT ?type ?comment ?topping ?closed WHERE {{
                ?type rdfs:subClassOf+ pizza:NamedPizza .
                FILTER(isIRI(?type) && ?type != pizza:NamedPizza)
                OPTIONAL {{ ?type rdfs:comment ?comment }}
                OPTIONAL {{ {TYPE_TOPPING_PATTERN} }}
                BIND(EXISTS {{
                    ?type rdfs:subClassOf+ ?closure .
                    ?closure owl:onProperty pizza:hasTopping ; owl:allValuesFrom ?allowed .
                }} AS ?closed)
            }}
            ORDER BY ?comment
        """)
        # Group rows by pizza type and collect unique toppings under each type.
        types = {}
        for row in rows:
            name = self.local(row.type)
            if name not in types:
                types[name] = {
                    "name": name,
                    "label": self.label(row.type),
                    "comment": str(row.comment) if row.comment is not None else None,
                    "closed": bool(row.closed),
                    "toppings": {},
                }
            if row.topping is not None:
                topping_name = self.local(row.topping)
                types[name]["toppings"][topping_name] = {
                    "name": topping_name,
                    "label": self.label(row.topping),
                }
        result = []
        for name in sorted(types):
            entry = types[name]
            toppings = entry["toppings"]
            entry["toppings"] = [toppings[topping] for topping in sorted(toppings)]
            result.append(entry)
        return result

    def pizzas(self, topping: str | None = None, min_calories: int | None = None,
               max_calories: int | None = None, vegetarian: bool = False) -> list[dict]:
        """Search pizza individuals with combinable topping and calorie filters."""
        # Add only the requested filters, then apply them together in one query.
        filters = []
        bindings = {}
        if topping is not None:
            # A topping can match the selected class itself or any subclass.
            bindings["wanted"] = self._check_class(topping, "PizzaTopping", "topping")
            filters.append(f"""
                FILTER EXISTS {{
                    {TYPE_TOPPING_PATTERN}
                    ?topping rdfs:subClassOf* ?wanted .
                }}
            """)
        if min_calories is not None:
            bindings["minimum"] = Literal(min_calories)
            filters.append("FILTER(?calories >= ?minimum)")
        if max_calories is not None:
            bindings["maximum"] = Literal(max_calories)
            filters.append("FILTER(?calories <= ?maximum)")
        if vegetarian:
            # Reject the pizza if the inner test finds a topping outside cheese or vegetables.
            filters.append(f"""
                FILTER NOT EXISTS {{
                    {TYPE_TOPPING_PATTERN}
                    FILTER NOT EXISTS {{
                        ?topping rdfs:subClassOf* ?vegetarianCategory .
                        VALUES ?vegetarianCategory {{ pizza:CheeseTopping pizza:VegetableTopping }}
                    }}
                }}
            """)

        rows = self.query(f"""
            SELECT DISTINCT ?pizza ?type ?calories WHERE {{
                {PIZZA_PATTERN}
                {" ".join(filters)}
            }}
        """, **bindings)
        return sorted((self._pizza_summary(row) for row in rows), key=lambda pizza: pizza["name"])

    def _pizza_summary(self, row) -> dict:
        """Build the common fields returned by pizza search and details."""
        return {
            "name": self.local(row.pizza),
            "label": self.label(row.pizza),
            "type": self.local(row.type),
            "typeLabel": self.label(row.type),
            "calories": to_python(row.calories) if row.calories is not None else None,
        }

    def pizza(self, name: str) -> dict:
        """Get one pizza's details, including its base type and topping categories."""
        # Look up the individual and read toppings from its pizza type.
        pizza = self.iri(name)
        rows = self.query(f"""
            SELECT DISTINCT ?pizza ?type ?calories ?baseType ?topping ?category WHERE {{
                {PIZZA_PATTERN}
                OPTIONAL {{
                    ?pizza pizza:hasBase/rdf:type ?baseType .
                    ?baseType rdfs:subClassOf+ pizza:PizzaBase .
                    FILTER(isIRI(?baseType))
                }}
                OPTIONAL {{
                    {TYPE_TOPPING_PATTERN}
                    OPTIONAL {{ {TOPPING_CATEGORY_PATTERN} }}
                }}
            }}
            ORDER BY ?type ?baseType ?category
        """, pizza=pizza)
        # A pizza can span several result rows, one for each matching topping.
        details = None
        toppings = {}
        for row in rows:
            if details is None:
                details = self._pizza_summary(row)
                details["base"] = self.local(row.baseType)
                details["baseLabel"] = self.label(row.baseType)
                details["addedByUser"] = (pizza, None, None) in self.added
            if row.topping is not None:
                topping_name = self.local(row.topping)
                if topping_name not in toppings:
                    toppings[topping_name] = {
                        "name": topping_name,
                        "label": self.label(row.topping),
                        "category": self.local(row.category),
                    }
        if details is None:
            raise NotFound(f"No pizza named {name!r}.")
        details["toppings"] = [toppings[topping] for topping in sorted(toppings)]
        return details

    # ------------------------------------------------------------------ #
    # Part B: storing knowledge
    # ------------------------------------------------------------------ #
    @staticmethod
    def _entity_label(name: str, label) -> Literal:
        # Use the supplied label or turn the local name into a readable label.
        if label is not None and not isinstance(label, str):
            raise InvalidInput("Label must be a string.")
        return Literal(label or split_camel(name))

    @staticmethod
    def _add_restriction(graph: Graph, cls, property_iri, quantifier, filler) -> None:
        """Add one OWL restriction to a class."""
        # A blank node holds the restriction and links it to the class.
        restriction = BNode()
        graph.add((cls, RDFS.subClassOf, restriction))
        graph.add((restriction, RDF.type, OWL.Restriction))
        graph.add((restriction, OWL.onProperty, property_iri))
        graph.add((restriction, quantifier, filler))

    def add_pizza(self, name, type, calories, base=None, label=None) -> dict:
        """Store a pizza individual and, when selected, its own base individual."""
        with self.lock:
            pizza = self._check_new_name(name, "pizza")
            pizza_type = self._check_class(type, "NamedPizza", "pizza type")
            pizza_label = self._entity_label(name, label)
            if isinstance(calories, str):
                try:
                    calories = int(calories)
                except ValueError:
                    calories = None
            if not isinstance(calories, int) or isinstance(calories, bool) or calories < 0:
                raise InvalidInput("Calories must be a non-negative whole number.")

            if base is not None:
                base_type = self._check_class(base, "PizzaBase", "pizza base")
                base_individual = self._check_new_name(f"{name}Base", "pizza base individual")

            new = Graph()
            new.add((pizza, RDF.type, OWL.NamedIndividual))
            # Link the individual to its named pizza type.
            new.add((pizza, RDF.type, pizza_type))
            new.add((pizza, RDFS.label, pizza_label))
            new.add((pizza, self.ns.hasCaloricContent, Literal(calories, datatype=XSD.integer)))
            if base is not None:
                # Link to a separate base individual and assign its base class.
                new.add((pizza, self.ns.hasBase, base_individual))
                new.add((base_individual, RDF.type, OWL.NamedIndividual))
                new.add((base_individual, RDF.type, base_type))

            self._commit(new)
            return self.pizza(name)

    def add_topping(self, name, parent, spiciness=None, label=None) -> dict:
        """Store a topping class with its parent and optional spiciness restriction."""
        with self.lock:
            topping = self._check_new_name(name, "topping")
            topping_label = self._entity_label(name, label)
            parent_class = (self.ns.PizzaTopping if parent == "PizzaTopping"
                            else self._check_class(parent, "PizzaTopping", "parent topping"))
            if spiciness is not None:
                levels = [level["name"] for level in self.spiciness_levels()]
                if spiciness not in levels:
                    raise InvalidInput(f"Unknown spiciness level {spiciness!r}.")

            new = Graph()
            new.add((topping, RDF.type, OWL.Class))
            new.add((topping, RDFS.label, topping_label))
            new.add((topping, RDFS.subClassOf, parent_class))
            if spiciness is not None:
                # Give the topping class a fixed spiciness value.
                self._add_restriction(new, topping, self.ns.hasSpiciness,
                                      OWL.hasValue, self.iri(spiciness))

            self._commit(new)
            return next(entry for entry in self.toppings() if entry["name"] == name)

    def add_pizza_type(self, name, toppings, closed=True, comment=None, label=None) -> dict:
        """Store a named pizza type with required toppings and optional closure."""
        with self.lock:
            pizza_type = self._check_new_name(name, "pizza type")
            pizza_label = self._entity_label(name, label)
            if not isinstance(toppings, list) or not toppings:
                raise InvalidInput("Toppings must be a non-empty list.")
            topping_classes = [self._check_class(topping, "PizzaTopping", "topping")
                               for topping in toppings]
            if len(set(topping_classes)) != len(topping_classes):
                raise InvalidInput("Toppings must not contain duplicates.")
            if not isinstance(closed, bool):
                raise InvalidInput("Closed must be true or false.")
            if comment is not None and not isinstance(comment, str):
                raise InvalidInput("Comment must be a string.")

            new = Graph()
            new.add((pizza_type, RDF.type, OWL.Class))
            new.add((pizza_type, RDFS.label, pizza_label))
            new.add((pizza_type, RDFS.subClassOf, self.ns.NamedPizza))
            if comment is not None:
                new.add((pizza_type, RDFS.comment, Literal(comment)))
            # Require at least one topping from each selected class.
            for topping in topping_classes:
                self._add_restriction(new, pizza_type, self.ns.hasTopping,
                                      OWL.someValuesFrom, topping)
            if closed:
                # Limit all toppings to the union of the selected classes.
                union = BNode()
                members = BNode()
                new.add((union, RDF.type, OWL.Class))
                new.add((union, OWL.unionOf, members))
                Collection(new, members, topping_classes)
                self._add_restriction(new, pizza_type, self.ns.hasTopping,
                                      OWL.allValuesFrom, union)

            self._commit(new)
            return next(entry for entry in self.pizza_types() if entry["name"] == name)

    def delete_pizza(self, name: str) -> None:
        """TODO (Task 10, optional): delete a pizza that was added through the API.

        * Raise NotFound if there is no such pizza, and Forbidden if the pizza is part of
          the original ontology (i.e. it is not in self.added).
        * Remove every triple with the pizza as subject or object from both self.graph and
          self.added, and do the same for its base individual. Then call self.save().
        """
        raise NotImplementedError("Task 10 (optional): KnowledgeBase.delete_pizza()")

    # ------------------------------------------------------------------ #
    # Generic access (given): used by the SPARQL console and, in Lab 4,
    # by an LLM that retrieves knowledge through this API.
    # ------------------------------------------------------------------ #
    def render(self, node) -> str | int | float | bool:
        """Human/LLM-readable form of a term. Blank-node class expressions are
        written in Manchester-like syntax, e.g. 'pizza:hasTopping some pizza:TomatoTopping'."""
        g = self.graph
        if isinstance(node, Literal):
            return to_python(node)
        if isinstance(node, URIRef):
            return self.short(node)

        def items(lst):
            # Render each entry of an RDF list.
            return [self.render(x) for x in Collection(g, lst)]

        prop = g.value(node, OWL.onProperty)
        if prop is not None:
            p = self.render(prop)
            if (value := g.value(node, OWL.someValuesFrom)) is not None:
                return f"{p} some {self.render(value)}"
            if (value := g.value(node, OWL.allValuesFrom)) is not None:
                return f"{p} only {self.render(value)}"
            if (value := g.value(node, OWL.hasValue)) is not None:
                return f"{p} value {self.render(value)}"
            for card, word in ((OWL.minQualifiedCardinality, "min"), (OWL.maxQualifiedCardinality, "max"),
                               (OWL.qualifiedCardinality, "exactly"), (OWL.minCardinality, "min"),
                               (OWL.maxCardinality, "max"), (OWL.cardinality, "exactly")):
                if (n := g.value(node, card)) is not None:
                    on_class = g.value(node, OWL.onClass)
                    suffix = f" {self.render(on_class)}" if on_class is not None else ""
                    return f"{p} {word} {n}{suffix}"
        if (lst := g.value(node, OWL.unionOf)) is not None:
            return "(" + " or ".join(map(str, items(lst))) + ")"
        if (lst := g.value(node, OWL.intersectionOf)) is not None:
            return "(" + " and ".join(map(str, items(lst))) + ")"
        if (lst := g.value(node, OWL.oneOf)) is not None:
            return "{" + ", ".join(map(str, items(lst))) + "}"
        if (datatype := g.value(node, OWL.onDatatype)) is not None:
            facets = []
            for facet in Collection(g, g.value(node, OWL.withRestrictions)):
                for p, o in g.predicate_objects(facet):
                    symbol = {XSD.minInclusive: ">=", XSD.maxInclusive: "<=",
                              XSD.minExclusive: ">", XSD.maxExclusive: "<"}.get(p, self.short(p))
                    facets.append(f"{symbol} {o}")
            return f"{self.render(datatype)}[{', '.join(facets)}]"
        return f"_:{node}"

    def describe(self, name: str) -> dict:
        """All statements about an entity (outgoing and incoming)."""
        term = self.iri(name)
        if not self.exists(name):
            raise NotFound(f"Nothing called {name!r} in the knowledge base.")
        return {
            "name": name,
            "iri": str(term),
            "label": self.label(term),
            "statements": [
                {"predicate": self.short(p), "object": self.render(o)}
                for p, o in sorted(self.graph.predicate_objects(term), key=lambda po: (str(po[0]), str(po[1])))
            ],
            "referencedBy": [
                {"subject": self.render(s), "predicate": self.short(p)}
                for s, p in sorted(self.graph.subject_predicates(term), key=lambda sp: (str(sp[1]), str(sp[0])))
                if isinstance(s, URIRef)
            ],
            "addedByUser": (term, None, None) in self.added,
        }

    def sparql(self, query: str) -> dict:
        """Run a read-only SPARQL query (SELECT, ASK, CONSTRUCT or DESCRIBE).

        rdflib's query parser does not accept SPARQL Update, so INSERT/DELETE
        are rejected here; new knowledge can only enter through add_*()."""
        if not isinstance(query, str) or not query.strip():
            raise InvalidInput("Missing SPARQL query.")
        try:
            result = self.query(query)
            if result.type == "ASK":
                return {"type": "ASK", "boolean": bool(result.askAnswer)}
            if result.type in ("CONSTRUCT", "DESCRIBE"):
                return {"type": result.type, "turtle": result.graph.serialize(format="turtle")}
            variables = [str(v) for v in result.vars]
            rows = []
            for i, row in enumerate(result):
                if i >= MAX_SPARQL_ROWS:
                    break
                rows.append({v: (self.render(row[v]) if row[v] is not None else None) for v in variables})
        except KBError:
            raise
        except Exception as error:  # parse errors, unsupported features, ...
            raise InvalidInput(f"SPARQL error: {error}") from None
        return {"type": "SELECT", "variables": variables, "rows": rows,
                "truncated": len(rows) == MAX_SPARQL_ROWS}

    def schema(self) -> dict:
        """Overview of the vocabulary: useful as context for an LLM in Lab 4."""
        def names(rdf_type):
            # List the named resources declared with this RDF type.
            return sorted(self.short(s) for s in set(self.graph.subjects(RDF.type, rdf_type))
                          if isinstance(s, URIRef))

        def properties(rdf_type):
            # Collect property names and any declared relationships.
            out = []
            for prop in sorted(set(self.graph.subjects(RDF.type, rdf_type)), key=str):
                entry = {"name": self.short(prop)}
                for key, predicate in (("domain", RDFS.domain), ("range", RDFS.range),
                                       ("inverseOf", OWL.inverseOf), ("subPropertyOf", RDFS.subPropertyOf)):
                    if (value := self.graph.value(prop, predicate)) is not None:
                        entry[key] = self.render(value)
                out.append(entry)
            return out

        return {
            "namespace": str(self.ns),
            "prefixes": {p: str(n) for p, n in self.prefixes.items()},
            "classes": names(OWL.Class),
            "objectProperties": properties(OWL.ObjectProperty),
            "dataProperties": properties(OWL.DatatypeProperty),
            "individuals": names(OWL.NamedIndividual),
            "triples": len(self.graph),
            "addedTriples": len(self.added),
            "warnings": self.warnings,
        }

    def export(self, fmt: str = "xml") -> str:
        """The whole knowledge base (ontology + added knowledge), e.g. to open in Protégé."""
        return self.graph.serialize(format=fmt)
