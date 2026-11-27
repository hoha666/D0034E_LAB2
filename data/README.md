# Part 1 ontology and runtime data

The submitted Part 1 ontology is included here as `pizza_tutorial.rdf`.
Use these steps to re-export an updated version from Protégé.

1. Open your ontology in Protégé.
2. **File > Save as...** and choose **RDF/XML Syntax**.
3. Save it as `data/pizza_tutorial.rdf` in this project.

The application reads the namespace from your file, but it expects the class and property
names from the tutorial (`Pizza`, `NamedPizza`, `PizzaTopping`, `hasTopping`, ...). If something
is missing, `python backend/app.py` tells you what.

The application reads the original RDF/XML file at startup. It writes new knowledge
to `data/added_knowledge.ttl` and reloads it on restart. Set the `PIZZA_STORE`
environment variable to a fresh path for an independent demonstration store.
