from flask import Flask, render_template, request, jsonify
import sqlite3, os, json
from datetime import datetime

app = Flask(__name__)
DB = os.path.join(os.path.dirname(__file__), "inventory.db")

# ── Database setup ────────────────────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                name     TEXT    NOT NULL,
                sku      TEXT    NOT NULL UNIQUE,
                category TEXT    DEFAULT '',
                qty      INTEGER DEFAULT 0,
                price    REAL    DEFAULT 0.0,
                reorder  INTEGER DEFAULT 10,
                created  TEXT    DEFAULT (datetime('now'))
            )
        """)
        # Seed data if empty
        if db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
            seed = [
                ("Blue T-Shirt",     "TSH-001", "Apparel",     42,  19.99, 10),
                ("Running Shoes",    "SHO-012", "Footwear",     8,  89.50, 10),
                ("Water Bottle",     "ACC-034", "Accessories",  0,  14.99,  5),
                ("Yoga Mat",         "FIT-007", "Fitness",     25,  34.00,  8),
                ("Wireless Earbuds", "TEC-021", "Electronics",  3,  59.99,  5),
                ("Notebook A5",      "STN-003", "Stationery", 120,   4.99, 20),
            ]
            db.executemany(
                "INSERT INTO items (name,sku,category,qty,price,reorder) VALUES (?,?,?,?,?,?)",
                seed
            )
        db.commit()

# ── Helper ────────────────────────────────────────────────────────────────────
def item_status(item):
    q, r = item["qty"], item["reorder"]
    if q == 0:    return "out"
    if q <= r:    return "low"
    return "in-stock"

def row_to_dict(row):
    d = dict(row)
    d["status"] = item_status(d)
    return d

# ── Routes ────────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/items", methods=["GET"])
def list_items():
    q      = request.args.get("q", "").lower()
    cat    = request.args.get("category", "")
    status = request.args.get("status", "")
    sort   = request.args.get("sort", "name")
    order  = request.args.get("order", "asc")

    allowed_sort = {"name","sku","category","qty","price","reorder"}
    if sort not in allowed_sort: sort = "name"
    order_sql = "ASC" if order == "asc" else "DESC"

    sql  = f"SELECT * FROM items WHERE 1=1"
    args = []
    if q:
        sql += " AND (LOWER(name) LIKE ? OR LOWER(sku) LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if cat:
        sql += " AND category = ?"
        args.append(cat)
    sql += f" ORDER BY {sort} {order_sql}"

    with get_db() as db:
        rows = [row_to_dict(r) for r in db.execute(sql, args).fetchall()]

    if status:
        rows = [r for r in rows if r["status"] == status]

    return jsonify(rows)

@app.route("/api/items", methods=["POST"])
def create_item():
    data = request.get_json()
    name    = data.get("name","").strip()
    sku     = data.get("sku","").strip()
    cat     = data.get("category","").strip()
    qty     = int(data.get("qty", 0))
    price   = float(data.get("price", 0))
    reorder = int(data.get("reorder", 10))

    if not name or not sku:
        return jsonify({"error": "Name and SKU are required"}), 400

    try:
        with get_db() as db:
            cur = db.execute(
                "INSERT INTO items (name,sku,category,qty,price,reorder) VALUES (?,?,?,?,?,?)",
                (name, sku, cat, qty, price, reorder)
            )
            db.commit()
            item = row_to_dict(db.execute("SELECT * FROM items WHERE id=?", (cur.lastrowid,)).fetchone())
        return jsonify(item), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": f"SKU '{sku}' already exists"}), 409

@app.route("/api/items/<int:item_id>", methods=["PUT"])
def update_item(item_id):
    data    = request.get_json()
    name    = data.get("name","").strip()
    sku     = data.get("sku","").strip()
    cat     = data.get("category","").strip()
    qty     = int(data.get("qty", 0))
    price   = float(data.get("price", 0))
    reorder = int(data.get("reorder", 10))

    if not name or not sku:
        return jsonify({"error": "Name and SKU are required"}), 400

    try:
        with get_db() as db:
            db.execute(
                "UPDATE items SET name=?,sku=?,category=?,qty=?,price=?,reorder=? WHERE id=?",
                (name, sku, cat, qty, price, reorder, item_id)
            )
            db.commit()
            row = db.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
            if not row:
                return jsonify({"error": "Item not found"}), 404
        return jsonify(row_to_dict(row))
    except sqlite3.IntegrityError:
        return jsonify({"error": f"SKU '{sku}' already exists"}), 409

@app.route("/api/items/<int:item_id>", methods=["DELETE"])
def delete_item(item_id):
    with get_db() as db:
        db.execute("DELETE FROM items WHERE id=?", (item_id,))
        db.commit()
    return jsonify({"ok": True})

@app.route("/api/stats", methods=["GET"])
def stats():
    with get_db() as db:
        rows = [row_to_dict(r) for r in db.execute("SELECT * FROM items").fetchall()]

    total_products = len(rows)
    total_units    = sum(r["qty"] for r in rows)
    total_value    = sum(r["qty"] * r["price"] for r in rows)
    low_count      = sum(1 for r in rows if r["status"] == "low")
    out_count      = sum(1 for r in rows if r["status"] == "out")
    categories     = sorted(set(r["category"] for r in rows if r["category"]))

    return jsonify({
        "total_products": total_products,
        "total_units":    total_units,
        "total_value":    round(total_value, 2),
        "low_count":      low_count,
        "out_count":      out_count,
        "categories":     categories,
    })

@app.route("/api/export/csv")
def export_csv():
    with get_db() as db:
        rows = [row_to_dict(r) for r in db.execute("SELECT * FROM items ORDER BY name").fetchall()]

    lines = ["Name,SKU,Category,Quantity,Price,Reorder At,Status"]
    for r in rows:
        line = ','.join(f'"{v}"' for v in [
            r["name"], r["sku"], r["category"], r["qty"],
            f"{r['price']:.2f}", r["reorder"],
            {"in-stock":"In stock","low":"Low stock","out":"Out of stock"}[r["status"]]
        ])
        lines.append(line)

    from flask import Response
    return Response(
        "\n".join(lines),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=inventory.csv"}
    )

# ── Run ───────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    init_db()
    print("\n  Inventory app running → http://localhost:5000\n")
    app.run(debug=True, port=5000)
