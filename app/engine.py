"""Independent synthetic reference engine. No real provider is called."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from uuid import uuid4


@dataclass(frozen=True)
class Principal:
    tenant: str
    actor: str
    can_write: bool


# Public fixture identifiers, deliberately not production credentials.
IDENTITIES = {
    "alpha-operator-demo": Principal("alpha", "operator-a", True),
    "alpha-viewer-demo": Principal("alpha", "viewer-a", False),
    "beta-operator-demo": Principal("beta", "operator-b", True),
}


class RuleError(Exception):
    def __init__(self, status: int, code: str):
        self.status, self.code = status, code


class Engine:
    def __init__(self, db_path, clock=None):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock or time.time
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
                CREATE TABLE IF NOT EXISTS products(tenant TEXT,id TEXT,name TEXT,
                  price_cents INTEGER CHECK(price_cents>=0),stock INTEGER CHECK(stock>=0),PRIMARY KEY(tenant,id));
                CREATE TABLE IF NOT EXISTS carts(tenant TEXT,id TEXT,status TEXT DEFAULT 'open',
                  version INTEGER DEFAULT 1,PRIMARY KEY(tenant,id));
                CREATE TABLE IF NOT EXISTS items(tenant TEXT,cart_id TEXT,product_id TEXT,quantity INTEGER CHECK(quantity>0),
                  PRIMARY KEY(tenant,cart_id,product_id),FOREIGN KEY(tenant,cart_id) REFERENCES carts(tenant,id),
                  FOREIGN KEY(tenant,product_id) REFERENCES products(tenant,id));
                CREATE TABLE IF NOT EXISTS confirmations(id TEXT PRIMARY KEY,tenant TEXT,cart_id TEXT,
                  cart_version INTEGER,expires_at REAL,consumed INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,tenant TEXT,cart_id TEXT,total_cents INTEGER,
                  UNIQUE(tenant,cart_id),FOREIGN KEY(tenant,cart_id) REFERENCES carts(tenant,id));
                CREATE TABLE IF NOT EXISTS idempotency(tenant TEXT,actor TEXT,key TEXT,request_hash TEXT,
                  status INTEGER,body TEXT,PRIMARY KEY(tenant,actor,key));
                CREATE TABLE IF NOT EXISTS handoffs(tenant TEXT,cart_id TEXT,reason TEXT,UNIQUE(tenant,cart_id));
                CREATE TABLE IF NOT EXISTS gateway_attempts(id INTEGER PRIMARY KEY,tenant TEXT,cart_id TEXT,outcome TEXT);
                CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,tenant TEXT,cart_id TEXT,action TEXT,outcome TEXT,at REAL);
            """)
            for tenant, price in [("alpha", 600), ("beta", 900)]:
                c.execute("INSERT OR IGNORE INTO products VALUES(?,?,?,?,?)", (tenant,"coffee","Sample coffee",price,20))
                c.execute("INSERT OR IGNORE INTO carts(tenant,id) VALUES(?,?)", (tenant, f"{tenant}-cart"))
            c.commit()

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            yield c
        finally:
            c.close()

    @contextmanager
    def transaction(self):
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.commit()
            except Exception:
                c.rollback()
                raise

    @staticmethod
    def require_writer(principal):
        if not principal.can_write:
            raise RuleError(403, "write_permission_required")

    @staticmethod
    def cart(c, tenant, cart_id):
        row = c.execute("SELECT * FROM carts WHERE tenant=? AND id=?", (tenant,cart_id)).fetchone()
        if row is None:
            raise RuleError(404, "cart_not_found")
        return row

    @staticmethod
    def summary(c, tenant, cart_id):
        row = c.execute("""SELECT COALESCE(SUM(i.quantity),0) quantity,
          COALESCE(SUM(i.quantity*p.price_cents),0) total_cents FROM items i JOIN products p
          ON p.tenant=i.tenant AND p.id=i.product_id WHERE i.tenant=? AND i.cart_id=?""", (tenant,cart_id)).fetchone()
        cart = Engine.cart(c,tenant,cart_id)
        return {"id":cart_id,"quantity":row["quantity"],"total_cents":row["total_cents"],
                "version":cart["version"],"status":cart["status"]}

    def confirm(self, principal, data):
        self.require_writer(principal)
        with self.transaction() as c:
            cart = self.cart(c,principal.tenant,data.cart_id)
            if not data.confirmed:
                raise RuleError(409,"explicit_confirmation_required")
            if cart["status"] != "open":
                raise RuleError(409,"cart_is_not_open")
            if not self.summary(c,principal.tenant,data.cart_id)["quantity"]:
                raise RuleError(409,"empty_cart")
            ticket = str(uuid4())
            c.execute("INSERT INTO confirmations(id,tenant,cart_id,cart_version,expires_at) VALUES(?,?,?,?,?)",
                      (ticket,principal.tenant,data.cart_id,cart["version"],self.clock()+300))
            return {"confirmation_id":ticket,"cart_version":cart["version"],"valid_for_seconds":300}

    def execute(self, principal, proposal, key, outcome="success"):
        # Scope and permission precede both effects and cached responses.
        self.require_writer(principal)
        payload = proposal.model_dump(mode="json")
        fingerprint = hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        a, t = proposal.arguments, principal.tenant
        with self.transaction() as c:
            cart = self.cart(c,t,a.cart_id)
            previous = c.execute("SELECT * FROM idempotency WHERE tenant=? AND actor=? AND key=?", (t,principal.actor,key)).fetchone()
            if previous:
                if previous["request_hash"] != fingerprint:
                    raise RuleError(409,"idempotency_key_payload_conflict")
                body = json.loads(previous["body"])
                body["replayed"] = True
                return previous["status"], body
            if proposal.tool == "add_item":
                if cart["status"] != "open":
                    raise RuleError(409,"cart_is_not_open")
                p = c.execute("SELECT * FROM products WHERE tenant=? AND id=?", (t,a.product_id)).fetchone()
                if p is None:
                    raise RuleError(404,"product_not_found")
                old = c.execute("SELECT quantity FROM items WHERE tenant=? AND cart_id=? AND product_id=?", (t,a.cart_id,a.product_id)).fetchone()
                quantity = (old["quantity"] if old else 0) + a.quantity
                if quantity > p["stock"]:
                    raise RuleError(409,"insufficient_stock")
                c.execute("""INSERT INTO items VALUES(?,?,?,?) ON CONFLICT(tenant,cart_id,product_id)
                  DO UPDATE SET quantity=excluded.quantity""", (t,a.cart_id,a.product_id,quantity))
                c.execute("UPDATE carts SET version=version+1 WHERE tenant=? AND id=?", (t,a.cart_id))
                status, body = 200, {"status":"cart_updated","cart":self.summary(c,t,a.cart_id)}
            elif proposal.tool == "request_handoff":
                if cart["status"] == "ordered":
                    raise RuleError(409,"cart_already_ordered")
                c.execute("INSERT OR IGNORE INTO handoffs VALUES(?,?,?)", (t,a.cart_id,a.reason))
                c.execute("UPDATE carts SET status='needs_review' WHERE tenant=? AND id=?", (t,a.cart_id))
                status, body = 202, {"status":"needs_review","reason":"human_requested"}
            else:
                status, body = self.checkout(c,t,cart,a,outcome)
            body["replayed"] = False
            c.execute("INSERT INTO idempotency VALUES(?,?,?,?,?,?)", (t,principal.actor,key,fingerprint,status,json.dumps(body)))
            c.execute("INSERT INTO audit(tenant,cart_id,action,outcome,at) VALUES(?,?,?,?,?)", (t,a.cart_id,proposal.tool,body["status"],self.clock()))
            return status, body

    def checkout(self, c, tenant, cart, a, outcome):
        if cart["status"] == "ordered":
            order = c.execute("SELECT id,cart_id,total_cents FROM orders WHERE tenant=? AND cart_id=?", (tenant,a.cart_id)).fetchone()
            return 200, {"status":"completed","order":dict(order),"already_completed":True}
        if cart["status"] == "needs_review":
            return 202, {"status":"needs_review","reason":"automatic_retry_blocked"}
        ticket = c.execute("SELECT * FROM confirmations WHERE id=? AND tenant=? AND cart_id=?", (a.confirmation_id,tenant,a.cart_id)).fetchone()
        if ticket is None or ticket["consumed"] or ticket["expires_at"] <= self.clock() or ticket["cart_version"] != cart["version"]:
            raise RuleError(409,"valid_current_confirmation_required")
        summary = self.summary(c,tenant,a.cart_id)
        if not summary["quantity"]:
            raise RuleError(409,"empty_cart")
        items = c.execute("""SELECT i.product_id,i.quantity,p.stock FROM items i JOIN products p
          ON p.tenant=i.tenant AND p.id=i.product_id WHERE i.tenant=? AND i.cart_id=?""", (tenant,a.cart_id)).fetchall()
        if any(i["quantity"] > i["stock"] for i in items):
            raise RuleError(409,"insufficient_stock")
        # A simulator counter, not an external payment or network operation.
        c.execute("INSERT INTO gateway_attempts(tenant,cart_id,outcome) VALUES(?,?,?)", (tenant,a.cart_id,outcome))
        if outcome == "uncertain":
            c.execute("UPDATE carts SET status='needs_review' WHERE tenant=? AND id=?", (tenant,a.cart_id))
            c.execute("INSERT OR IGNORE INTO handoffs VALUES(?,?,?)", (tenant,a.cart_id,"downstream_result_unknown"))
            return 202, {"status":"needs_review","reason":"downstream_result_unknown"}
        order = {"id":str(uuid4()),"cart_id":a.cart_id,"total_cents":summary["total_cents"]}
        c.execute("INSERT INTO orders VALUES(?,?,?,?)", (order["id"],tenant,a.cart_id,order["total_cents"]))
        for item in items:
            c.execute("UPDATE products SET stock=stock-? WHERE tenant=? AND id=?", (item["quantity"],tenant,item["product_id"]))
        c.execute("UPDATE carts SET status='ordered' WHERE tenant=? AND id=?", (tenant,a.cart_id))
        c.execute("UPDATE confirmations SET consumed=1 WHERE id=?", (a.confirmation_id,))
        return 200, {"status":"completed","order":order}

    def state(self, principal):
        tenant = principal.tenant
        with self.connect() as c:
            return {"tenant":tenant,"cart":self.summary(c,tenant,f"{tenant}-cart"),
                "orders":[dict(r) for r in c.execute("SELECT id,cart_id,total_cents FROM orders WHERE tenant=?", (tenant,))],
                "handoffs":[dict(r) for r in c.execute("SELECT cart_id,reason FROM handoffs WHERE tenant=?", (tenant,))],
                "simulated_gateway_attempts":c.execute("SELECT COUNT(*) FROM gateway_attempts WHERE tenant=?", (tenant,)).fetchone()[0],
                "audit":[dict(r) for r in c.execute("SELECT action,outcome FROM audit WHERE tenant=? ORDER BY id DESC LIMIT 20", (tenant,))]}
