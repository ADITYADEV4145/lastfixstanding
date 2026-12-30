# Checkout sold more hoodies than we had

This is a synthetic issue about LastDrop, the demo shop in this repository. There is no real shop, no real customer and no real payment behind it.

I look after the checkout for a small merch shop. Yesterday we put one last hoodie up for sale and announced the time. A lot of people clicked buy in the first second.

**What happened**

- Several buyers got a confirmed order for the same hoodie.
- `GET /items/last-drop` now shows a negative stock.
- A few buyers who clicked twice, or whose phone lost the connection and tried again, have two orders with the same `request_id`.

**What should happen**

- One hoodie, one order. Everyone else is told it is sold out.
- Sending the same `request_id` again returns the order that already exists.
- Whoever has a confirmed order was charged for it once, and nobody else was charged.
- If a payment is declined or the payment service is down, the hoodie stays for sale.

**How to see it**

Start the shop with one item in stock and send about twenty `POST /purchase` requests at the same moment, each from a different buyer. It happens nearly every time. With one buyer at a time everything looks fine, and the existing tests pass.

**Our setup**

FastAPI and SQLite, one database file. We normally run two worker processes, and we restart the service whenever we deploy, sometimes during a sale.

Please keep the routes, the status codes and the existing table columns as they are, because the shop's app depends on them. It should not get noticeably slower either.
