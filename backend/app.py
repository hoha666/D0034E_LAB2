"""
Flask backend of the Pizza knowledge application (starter code).

Run from the project folder:
    python backend/app.py
and open http://localhost:8000 in a browser. The REST API lives under /api.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

from kb import InvalidInput, KBError, KnowledgeBase, OntologyError

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"
DEFAULT_ONTOLOGY = ROOT / "data" / "pizza_tutorial.rdf"
DEFAULT_STORE = ROOT / "data" / "added_knowledge.ttl"

# A machine-readable description of the API. GET /api returns it, so that
# a client (or, in Lab 4, an LLM) can discover what the API can do.
ENDPOINTS = [
    {"method": "GET", "path": "/api", "description": "This list of endpoints."},
    {"method": "GET", "path": "/api/schema", "description": "Namespace, prefixes, classes, properties and individuals of the ontology."},
    {"method": "GET", "path": "/api/toppings", "description": "All topping classes with parent, top-level category and spiciness."},
    {"method": "GET", "path": "/api/bases", "description": "All pizza base classes."},
    {"method": "GET", "path": "/api/spiciness", "description": "The spiciness levels (Hot, Medium, Mild)."},
    {"method": "GET", "path": "/api/pizza-types", "description": "All named pizza types with their toppings."},
    {"method": "GET", "path": "/api/pizzas", "description": "Pizza individuals.",
     "query": {"topping": "topping or topping category, e.g. MeatTopping",
               "minCalories": "integer, inclusive", "maxCalories": "integer, inclusive",
               "vegetarian": "true/false"}},
    {"method": "GET", "path": "/api/pizzas/<name>", "description": "Details of one pizza: type, calories, base, toppings."},
    {"method": "GET", "path": "/api/entity/<name>", "description": "All statements about any entity (class, individual or property)."},
    {"method": "GET", "path": "/api/export", "description": "The whole knowledge base as RDF/XML (?format=turtle for Turtle)."},
    {"method": "POST", "path": "/api/sparql", "description": "Run a read-only SPARQL query. Prefixes pizza:, owl:, rdf:, rdfs:, xsd: are predefined.",
     "body": {"query": "SELECT ..."}},
    {"method": "POST", "path": "/api/pizzas", "description": "Add a pizza individual.",
     "body": {"name": "MargheritaPizza3", "type": "MargheritaPizza", "calories": 250, "base": "ThinAndCrispyBase (optional)", "label": "(optional)"}},
    {"method": "POST", "path": "/api/toppings", "description": "Add a topping class.",
     "body": {"name": "BasilTopping", "parent": "VegetableTopping", "spiciness": "Hot/Medium/Mild (optional)", "label": "(optional)"}},
    {"method": "POST", "path": "/api/pizza-types", "description": "Add a named pizza type.",
     "body": {"name": "CapricciosaPizza", "toppings": ["MozzarellaTopping", "TomatoTopping", "HamTopping", "MushroomTopping"],
              "closed": True, "comment": "(optional)", "label": "(optional)"}},
]


def create_app(ontology_path: str | Path | None = None, store_path: str | Path | None = None) -> Flask:
    # Set up Flask with the frontend files and a shared knowledge base.
    ontology_path = ontology_path or os.environ.get("PIZZA_ONTOLOGY", DEFAULT_ONTOLOGY)
    store_path = store_path or os.environ.get("PIZZA_STORE", DEFAULT_STORE)

    app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")
    app.json.sort_keys = False
    kb = KnowledgeBase(ontology_path, store_path)
    app.config["KB"] = kb

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def json_body() -> dict:
        # Accept a JSON object as the request body.
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise InvalidInput("Expected a JSON object in the request body.")
        return data

    def int_arg(name: str) -> int | None:
        # Parse an optional integer from the URL query string.
        value = request.args.get(name)
        if value in (None, ""):
            return None
        try:
            return int(value)
        except ValueError:
            raise InvalidInput(f"{name} must be an integer.") from None

    @app.errorhandler(KBError)
    def handle_kb_error(error: KBError):
        # Send the knowledge base error as JSON with its HTTP status.
        return jsonify(error=str(error)), error.status

    @app.errorhandler(NotImplementedError)
    def handle_not_implemented(error: NotImplementedError):
        # Return HTTP 501 for features without an implementation.
        return jsonify(error=f"Not implemented yet: {error}"), 501

    @app.errorhandler(404)
    def handle_not_found(error):
        # Return JSON for missing API routes and Flask's default page elsewhere.
        if request.path.startswith("/api"):
            return jsonify(error=f"No endpoint {request.method} {request.path}. See GET /api."), 404
        return error

    @app.errorhandler(405)
    def handle_bad_method(error):
        # Return a JSON error when the route disallows the HTTP method.
        return jsonify(error=f"Method {request.method} not allowed on {request.path}."), 405

    # ------------------------------------------------------------------ #
    # Frontend
    # ------------------------------------------------------------------ #
    @app.get("/")
    def index():
        # Serve the page that loads the frontend JavaScript and styles.
        return send_from_directory(FRONTEND_DIR, "index.html")

    # ------------------------------------------------------------------ #
    # Retrieve knowledge
    # ------------------------------------------------------------------ #
    @app.get("/api")
    def api_index():
        # Tell clients which endpoints are available and what they accept.
        return jsonify(endpoints=ENDPOINTS)

    @app.get("/api/schema")
    def get_schema():
        # Summarize the ontology's classes, properties, and individuals.
        return jsonify(kb.schema())

    @app.get("/api/toppings")
    def get_toppings():
        # Return the topping hierarchy with category and spiciness data.
        return jsonify(kb.toppings())

    @app.get("/api/bases")
    def get_bases():
        # List the base types offered in the add-pizza form.
        return jsonify(kb.bases())

    @app.get("/api/spiciness")
    def get_spiciness():
        # List the spiciness levels offered in the add-topping form.
        return jsonify(kb.spiciness_levels())

    @app.get("/api/pizza-types")
    def get_pizza_types():
        # List named pizza types with their required toppings.
        return jsonify(kb.pizza_types())

    @app.get("/api/pizzas")
    def get_pizzas():
        # Convert URL filters into arguments for the pizza search.
        return jsonify(kb.pizzas(
            topping=request.args.get("topping") or None,
            min_calories=int_arg("minCalories"),
            max_calories=int_arg("maxCalories"),
            vegetarian=request.args.get("vegetarian", "").lower() in ("1", "true", "yes"),
        ))

    @app.get("/api/pizzas/<name>")
    def get_pizza(name: str):
        # Look up the details of the pizza named in the URL.
        return jsonify(kb.pizza(name))

    @app.get("/api/entity/<name>")
    def get_entity(name: str):
        # Return the RDF statements about the named entity.
        return jsonify(kb.describe(name))

    @app.get("/api/export")
    def export():
        # Offer the combined graph as an RDF/XML or Turtle download.
        fmt = request.args.get("format", "xml")
        if fmt not in ("xml", "turtle"):
            raise InvalidInput("format must be 'xml' or 'turtle'.")
        mimetype = "application/rdf+xml" if fmt == "xml" else "text/turtle"
        filename = "pizza_knowledge.rdf" if fmt == "xml" else "pizza_knowledge.ttl"
        return Response(kb.export(fmt), mimetype=mimetype,
                        headers={"Content-Disposition": f"attachment; filename={filename}"})

    @app.post("/api/sparql")
    def run_sparql():
        # Pass the submitted query to the read-only SPARQL handler.
        return jsonify(kb.sparql(json_body().get("query")))

    # ------------------------------------------------------------------ #
    # Store knowledge
    # ------------------------------------------------------------------ #
    @app.post("/api/pizzas")
    def post_pizza():
        # Create a pizza individual from JSON and respond with HTTP 201.
        data = json_body()
        pizza = kb.add_pizza(
            name=data.get("name"),
            type=data.get("type"),
            calories=data.get("calories"),
            base=data.get("base"),
            label=data.get("label"),
        )
        return jsonify(pizza), 201

    @app.post("/api/toppings")
    def post_topping():
        # Create a topping class from JSON and respond with HTTP 201.
        data = json_body()
        topping = kb.add_topping(
            name=data.get("name"),
            parent=data.get("parent"),
            spiciness=data.get("spiciness"),
            label=data.get("label"),
        )
        return jsonify(topping), 201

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

    @app.delete("/api/pizzas/<name>")
    def delete_pizza(name: str):
        # TODO (Task 10, optional): call kb.delete_pizza(name) and return an empty
        # response with status 204 (No Content).
        raise NotImplementedError("Task 10 (optional): DELETE /api/pizzas/<name>")

    return app


if __name__ == "__main__":
    # Start the local development server when this file is run directly.
    try:
        application = create_app()
    except OntologyError as error:
        sys.exit(f"\nCannot start the application:\n{error}\n")
    for warning in application.config["KB"].warnings:
        print(f"Warning: {warning}")
    port = int(os.environ.get("PORT", 8000))
    application.run(host="127.0.0.1", port=port, debug=True)
