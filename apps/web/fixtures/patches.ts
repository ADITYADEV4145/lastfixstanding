export const atomicPatch = `diff --git a/demo/lastdrop/app/main.py b/demo/lastdrop/app/main.py
index 73ebe2e..0aab486 100644
--- a/demo/lastdrop/app/main.py
+++ b/demo/lastdrop/app/main.py
@@ -65,18 +65,19 @@ def purchase(body: Purchase) -> JSONResponse:
         if existing is not None:
             return order_json(existing)
 
-        if item["stock"] < body.quantity:
+        if not store.take_stock(conn, body.item_id, body.quantity):
             return error(409, "sold_out")
 
         try:
             authoriser_client.authorise(body.request_id, item["price_cents"] * body.quantity)
         except authoriser_client.Declined:
+            store.return_stock(conn, body.item_id, body.quantity)
             return error(402, "declined")
         except authoriser_client.AuthoriserUnavailable:
+            store.return_stock(conn, body.item_id, body.quantity)
             return error(503, "authoriser_unavailable")
 
         order = store.add_order(conn, body.item_id, body.buyer_id, body.request_id, body.quantity)
-        store.reduce_stock(conn, body.item_id, body.quantity)
         return order_json(order, 201)
     finally:
         conn.close()
diff --git a/demo/lastdrop/app/store.py b/demo/lastdrop/app/store.py
index 96099eb..1f9599c 100644
--- a/demo/lastdrop/app/store.py
+++ b/demo/lastdrop/app/store.py
@@ -54,6 +54,15 @@ def add_order(
     return order
 
 
-def reduce_stock(conn: sqlite3.Connection, item_id: str, quantity: int) -> None:
+def take_stock(conn: sqlite3.Connection, item_id: str, quantity: int) -> bool:
     with conn:
-        conn.execute("UPDATE items SET stock = stock - ? WHERE item_id = ?", (quantity, item_id))
+        changed = conn.execute(
+            "UPDATE items SET stock = stock - ? WHERE item_id = ? AND stock >= ?",
+            (quantity, item_id, quantity),
+        )
+    return changed.rowcount == 1
+
+
+def return_stock(conn: sqlite3.Connection, item_id: str, quantity: int) -> None:
+    with conn:
+        conn.execute("UPDATE items SET stock = stock + ? WHERE item_id = ?", (quantity, item_id))
`;

export const leasePatch = `diff --git a/demo/lastdrop/app/main.py b/demo/lastdrop/app/main.py
index 73ebe2e..b27c12a 100644
--- a/demo/lastdrop/app/main.py
+++ b/demo/lastdrop/app/main.py
@@ -61,22 +61,24 @@ def purchase(body: Purchase) -> JSONResponse:
         if item is None:
             return error(404, "unknown_item")
 
-        existing = store.find_order_by_request(conn, body.request_id)
-        if existing is not None:
-            return order_json(existing)
-
-        if item["stock"] < body.quantity:
+        order_id = store.reserve(conn, body)
+        if order_id is None:
             return error(409, "sold_out")
 
         try:
-            authoriser_client.authorise(body.request_id, item["price_cents"] * body.quantity)
+            charge_id = authoriser_client.authorise(
+                body.request_id, item["price_cents"] * body.quantity
+            )
         except authoriser_client.Declined:
+            store.release(conn, order_id)
             return error(402, "declined")
         except authoriser_client.AuthoriserUnavailable:
+            store.release(conn, order_id)
             return error(503, "authoriser_unavailable")
 
-        order = store.add_order(conn, body.item_id, body.buyer_id, body.request_id, body.quantity)
-        store.reduce_stock(conn, body.item_id, body.quantity)
-        return order_json(order, 201)
+        if not store.confirm(conn, order_id):
+            authoriser_client.void(charge_id)
+            return error(503, "authoriser_unavailable")
+        return order_json(store.get_order(conn, order_id), 201)
     finally:
         conn.close()
diff --git a/demo/lastdrop/app/store.py b/demo/lastdrop/app/store.py
index 96099eb..b8a7519 100644
--- a/demo/lastdrop/app/store.py
+++ b/demo/lastdrop/app/store.py
@@ -54,6 +54,27 @@ def add_order(
     return order
 
 
-def reduce_stock(conn: sqlite3.Connection, item_id: str, quantity: int) -> None:
+LEASE = timedelta(seconds=3)
+
+
+def release_expired(conn: sqlite3.Connection) -> None:
+    now = datetime.now(UTC).isoformat()
     with conn:
-        conn.execute("UPDATE items SET stock = stock - ? WHERE item_id = ?", (quantity, item_id))
+        for row in conn.execute(
+            "SELECT order_id FROM orders WHERE status = 'reserved' AND lease_until < ?", (now,)
+        ).fetchall():
+            _give_back(conn, row["order_id"])
+
+
+def confirm(conn: sqlite3.Connection, order_id: str) -> bool:
+    with conn:
+        done = conn.execute(
+            "UPDATE orders SET status = 'confirmed' WHERE order_id = ? AND status = 'reserved'",
+            (order_id,),
+        )
+    return done.rowcount == 1
+
+
+def release(conn: sqlite3.Connection, order_id: str) -> None:
+    with conn:
+        _give_back(conn, order_id)
`;

export const lockPatch = `diff --git a/demo/lastdrop/app/main.py b/demo/lastdrop/app/main.py
index 73ebe2e..5d1c0b2 100644
--- a/demo/lastdrop/app/main.py
+++ b/demo/lastdrop/app/main.py
@@ -1,4 +1,5 @@
 import sqlite3
+import threading
 from typing import Annotated
 
 from fastapi import FastAPI
@@ -8,6 +9,7 @@ from pydantic import BaseModel, Field
 from app import authoriser_client, store
 
 app = FastAPI(title="LastDrop")
+checkout = threading.Lock()
 
 
 class Purchase(BaseModel):
@@ -54,6 +56,7 @@ def get_order(order_id: str) -> JSONResponse:
 @app.post("/purchase")
 def purchase(body: Purchase) -> JSONResponse:
     conn = store.connect()
+    checkout.acquire()
     try:
         item = store.get_item(conn, body.item_id)
         if item is None:
@@ -80,3 +83,4 @@ def purchase(body: Purchase) -> JSONResponse:
         return order_json(order, 201)
     finally:
+        checkout.release()
         conn.close()
`;
