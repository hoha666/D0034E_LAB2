# D0034E Lab 2 - Pizza Knowledge Application

The app uses Flask, RDFLib, and plain JavaScript. It loads the included Part 1 ontology,
queries it with SPARQL, and stores user additions as RDF.

## Run

Use Python 3.10 or later. Open a terminal in the extracted project folder.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe backend\app.py
```

**macOS or Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python backend/app.py
```

Open [the application](http://127.0.0.1:8000) in a browser. [GET /api](http://127.0.0.1:8000/api)
lists the supported endpoints and request fields.

## Verify

Run the required suite from another terminal in the same folder.

```powershell
.\.venv\Scripts\python.exe -m pytest -v -k "not test_delete_pizza"
```

On macOS or Linux, use `.venv/bin/python` as the interpreter. The suite runs 52 tests
against the supplied fixture and the included Part 1 ontology. The filter excludes the
test for optional Task 10.

## Oral demonstration

1. Open **Toppings** to show the hierarchy and spiciness values. Open **Menu** to show
   the named pizza types and their topping restrictions.
2. In **Add knowledge**, create `GardenBasilTopping` below `VegetableTopping`. Create
   `GardenHerbPizza` with that topping, `MozzarellaTopping`, and `TomatoTopping`.
   Keep **Only these toppings** checked.
3. Add `GardenHerbPizza1` of that type with 275 kcal and base `ThinAndCrispyBase`.
   The app shows the stored triples after each addition.
4. In **Pizzas**, filter by the new topping, set **Max kcal** to 299, and select
   **Vegetarian**. Open the result to see its type, calories, base, and topping categories.
5. Select **Export RDF**, then open the downloaded file in Protégé. The new type and its
   individual appear alongside the Part 1 entities.

For a repeat demonstration, use fresh entity names or point the `PIZZA_STORE`
environment variable at a fresh Turtle file before starting the app.

## Project files

- `data/pizza_tutorial.rdf` is the original Part 1 ontology. The app reads it at startup.
- `data/added_knowledge.ttl` is created on the first successful write and loaded on
  restart. **Export RDF** combines both graphs for sharing or inspection.
- `backend/kb.py` contains the RDF storage and SPARQL queries. `backend/app.py` exposes
  the JSON API, and `frontend/` contains the browser interface.
- [Lab 2 report](output/pdf/lab2-report.pdf) answers Q1-Q6 and shows the Protégé export.
