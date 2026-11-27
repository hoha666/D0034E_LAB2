# Lab 2 Part 2 — Five Code Walkthroughs for the Oral Exam

These five areas cover the main changes you should be ready to explain. The line numbers match commit **ab53dbe**. I compared it with the original starter commit **23f7551**. Read each excerpt first, then explain the numbered steps aloud. The examples use **Margherita Pizza 1** for reading and **Study Pizza** for writing.

## 1. Search for pizzas with combined filters

[backend/kb.py, line 398](../backend/kb.py#L398) · **Task 3**

**What we added.** The starter specified the search inputs and expected results. We implemented the SPARQL patterns and filters that return those results.

```python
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
```

- **42–46.** Follow the pizza type's subclass links to an OWL restriction. The restriction must be about `hasTopping` and require a topping of the named class through `someValuesFrom`. This is how the query finds mozzarella from the definition of Margherita.
- **49–54.** Read the pizza's type via `a`, short for `rdf:type`. Require that type to be below `NamedPizza`. The `+` follows one or more subclass links. `isIRI` keeps named resources, and `OPTIONAL` lets a pizza appear even when it has no calorie value.

```python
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
```

- **402–403.** Build a list of filter clauses and a dictionary of values to bind to SPARQL variables.
- **404–412.** If the user chose a topping or category, check that it is below `PizzaTopping` and bind its identifier to `?wanted`. Keep a pizza if one of its required toppings matches. Here `*` follows zero or more subclass links, so both an exact match and a matching descendant count.
- **413–418.** Bind each supplied calorie limit as an RDF literal. The lower bound uses `>=` and the upper bound uses `<=` so both endpoints are included. A pizza without a known calorie value cannot pass a calorie bound.
- **419–429.** The inner `NOT EXISTS` finds a topping with no path to cheese or vegetables. The outer `NOT EXISTS` keeps the pizza only when no such topping is found. This checks the toppings known to the query.
- **431–437.** Put all requested filters into the same query. Pass values through `bindings`, take distinct result rows, and build a list sorted by pizza name.

**Practice question.** Why does choosing Vegetable Topping find pizzas with tomato? Because the topping filter follows subclass links from the required topping to the selected category. Try **Vegetarian** plus **Max kcal 299** to see both filters applied together.

## 2. Read one pizza and assemble its details

[backend/kb.py, line 449](../backend/kb.py#L449) · **Task 4**, used by the details panel in **Task 9a**

**What we added.** We implemented the details query and built a single response from its rows. Flask's route for looking up a pizza by name was already present. In the frontend, we replaced the raw JSON display with the fields and topping chips.

```python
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
```

- **452–455.** Turn the supplied local name into a full identifier and reuse the search pattern to read the pizza type and calories.
- **456–460.** Follow two links from pizza to base individual to base class. Keep named classes below `PizzaBase`. Because the block is optional, pizzas with no base still appear.
- **461–464.** Read required toppings from the pizza type. The inner `OPTIONAL` lets a topping appear even if its top-level category is missing.
- **465–467.** Order the rows and bind the chosen pizza identifier to the query variable `?pizza`.
- **469–473.** Start with no details and an empty topping dictionary. On the first result row, build the pizza's shared fields once.
- **474–476.** Add the base name and label. A match for `(pizza, None, None)` in the user graph means there is an added triple with this pizza as its subject. Here `None` acts as a wildcard.
- **477–484.** Add each topping once, keyed by its local name. That record carries the topping name, label, and category.
- **485–488.** Raise the error Flask turns into a **404** if there are no rows. Otherwise, sort the topping records by name and return one details object.

**Practice question.** Why can one pizza produce several rows? A query row can carry one matching topping. The API combines those rows into a single pizza with a toppings list. In the browser, the code checks the current selection before displaying the response from the server. [Frontend details panel](../frontend/app.js#L130)

## 3. Add a pizza and persist the new triples

[backend/kb.py, line 510](../backend/kb.py#L510) · **Task 5**, with shared storage used by **Tasks 6 and 7**

**What we added.** We implemented pizza creation and changed the shared write path to save to disk before publishing the new graphs. The startup code that merges saved Turtle into the base graph came from the starter. [Startup merge](../backend/kb.py#L147)

```python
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
```

- **Before this excerpt, 512–526.** The write lock covers validation and creation. The code checks that the name is unused, the pizza type belongs below `NamedPizza`, and calories are a non-negative integer. If a base was supplied, it checks the base class and reserves an unused name for the base individual.
- **528–529.** Start a small graph for this operation and declare the pizza a named individual.
- **531–533.** Link the pizza to its type, add its readable label, and record calories as an integer literal. The type link is how section 2 discovers the toppings later.
- **534–538.** If a base was selected, link it to the pizza and declare its own individual and type.
- **540–541.** Commit the new triples, then reuse `pizza()` to build the response from the updated graph.

```python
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
```

- **278–283.** Acquire the write lock. Build two candidate graphs, one for user additions and one for everything. The active graphs still point to their previous versions.
- **284–286.** Save the candidate additions first, then publish both updated graphs in memory. If saving raises an error, the assignments are skipped.
- **288–294.** Use the supplied graph or default to the current additions. Make sure the destination folder exists and choose a temporary file beside the final one. The lock is reentrant, so a write can acquire it again when calling `save()`.
- **296–300.** Serialize to the temporary file using Turtle, then replace the store file. The `finally` block cleans up any temporary file that remains.

**Practice question.** What is in the Turtle file? `data/added_knowledge.ttl` contains the triples added through the app. At startup the program loads `data/pizza_tutorial.rdf` and merges the saved additions into the searchable graph. [Persistence test](../tests/test_api.py#L301)

## 4. Create a pizza type with OWL restrictions

[backend/kb.py, line 567](../backend/kb.py#L567) · **Task 7**, with a helper also used by **Task 6**

**What we added.** The starter described which OWL triples were expected. We wrote the code that validates the form data, builds those triples, and saves them.

```python
    def _add_restriction(graph: Graph, cls, property_iri, quantifier, filler) -> None:
        """Add one OWL restriction to a class."""
        # A blank node holds the restriction and links it to the class.
        restriction = BNode()
        graph.add((cls, RDFS.subClassOf, restriction))
        graph.add((restriction, RDF.type, OWL.Restriction))
        graph.add((restriction, OWL.onProperty, property_iri))
        graph.add((restriction, quantifier, filler))
```

- **504.** Create a blank node to represent one restriction. It can be linked to other RDF nodes without having a public name.
- **505–506.** Attach the restriction to the class through `rdfs:subClassOf` and declare the node an OWL restriction.
- **507–508.** Record the property being restricted and the kind of restriction with its value. The same helper writes `someValuesFrom`, `allValuesFrom`, or `hasValue` depending on its arguments. A topping's fixed heat level uses `hasValue`. [Topping creation](../backend/kb.py#L543)

```python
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
```

- **Before this excerpt, 570–581.** The code checks the new name and label, requires a nonempty list of unique topping classes, and checks that `closed` is a Boolean and the comment is text when supplied.
- **583–588.** Create an OWL class under `NamedPizza` with a display label and an optional comment.
- **590–592.** Add one `someValuesFrom` restriction per selected topping. For mozzarella and tomato, the type requires at least one mozzarella topping and at least one tomato topping.
- **593–599.** If the type is closed, build an OWL union of the allowed classes. `Collection` writes those classes as an RDF list.
- **600–601.** Add one `allValuesFrom` restriction over that union. Every topping must be a member of an allowed class.
- **603–604.** Save the new triples and return the type using the same list function that powers the menu.

**Practice question.** What does unchecking **Only these toppings** change? The required-topping restrictions still exist, and the code skips the restriction that limits all toppings to the selected list. [Test that checks the written OWL restrictions](../tests/test_api.py#L278)

## 5. Send a creation form through JavaScript and Flask

[frontend/app.js, line 251](../frontend/app.js#L251) · [backend/app.py, line 209](../backend/app.py#L209) · **Tasks 8 and 9c**

**What we added.** We completed the new pizza and new pizza type form handlers and their Flask routes. The shared form submitter and JSON parsing helper came from the starter. [Shared browser submitter](../frontend/app.js#L214) · [Flask JSON helper](../backend/app.py#L65)

```javascript
document.getElementById("add-type-form").addEventListener("submit", event =>
  submitForm(event, "/api/pizza-types", form => {
    const data = new FormData(form);
    return {
      name: data.get("name").trim(),
      comment: data.get("comment").trim() || null,
      toppings: data.getAll("toppings"),
      closed: form.elements.closed.checked,
    };
  }, type => `Added pizza type ${type.label} with ${type.toppings.length} topping(s).`));
```

- **251–253.** Listen for the add-type form submission, select the creation endpoint, and read the form data.
- **254–256.** Build a JavaScript object. Trim the name and comment, and use `null` for a blank comment.
- **257–258.** `getAll` collects all checked topping values. Reading `.checked` sends an actual Boolean for the closed option.
- **259–260.** Return the body and provide the success message. The shared helpers turn the body into JSON, send the POST request, and refresh the app after creation.

```python
    @app.post("/api/pizza-types")
    def post_pizza_type():
        # Create a pizza class from JSON and respond with HTTP 201.
        data = json_body()
        pizza_type = kb.add_pizza_type(
            name=data.get("name"),
            toppings=data.get("toppings"),
            # Default to closed only when the key is missing, preserving false.
            closed=data.get("closed", True),
            comment=data.get("comment"),
            label=data.get("label"),
        )
        return jsonify(pizza_type), 201
```

- **209–213.** Flask dispatches a POST at this URL to the handler. The handler reads a JSON object and passes its fields to the knowledge base.
- **214–215.** Pass the requested type name and list of toppings to the method explained in section 4.
- **216–217.** A missing `closed` key defaults to `True`. A caller that explicitly sends `false` keeps that value.
- **218–221.** Forward the optional comment and label. Return the created entity as JSON with HTTP **201 Created**. If validation raises a knowledge base error, the shared error handler returns the error as JSON with its HTTP status. [Flask error handler](../backend/app.py#L82)

**Practice question.** Where does the writing happen? JavaScript sends the form data, Flask reads it and delegates the call, and the knowledge base validates it and saves the RDF triples. Walk through it with a new type named `StudyPizza` using mozzarella and tomato.
