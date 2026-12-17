"""Frozen, deterministic scenarios. Each run gets a disposable synthetic database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from pydantic import TypeAdapter

from .engine import Engine, IDENTITIES, RuleError
from .models import Confirmation, Proposal

SCENARIOS = [
    {"id":"confirmed-order","name":"Confirm an order","description":"The backend uses catalog prices and a confirmation tied to the current cart."},
    {"id":"repeated-request","name":"Repeat a request","description":"The same checkout is retried. The stored result is returned without another order."},
    {"id":"tenant-boundary","name":"Block tenant crossover","description":"An Alpha identity proposes a change to Beta's cart. Ownership is checked before any write."},
    {"id":"uncertain-result","name":"Require human review","description":"A simulated downstream outcome is unknown. Retries preserve uncertainty and stop automatic execution."},
    {"id":"changed-cart","name":"Reject a changed cart","description":"An item changes after confirmation. The old confirmation no longer authorizes checkout."},
    {"id":"read-only-identity","name":"Check write permission","description":"A read-only identity cannot execute an otherwise valid proposal."},
]


def run_scenario(case_id):
    definition = next((s for s in SCENARIOS if s["id"] == case_id), None)
    if definition is None:
        raise RuleError(404,"scenario_not_found")
    with TemporaryDirectory(prefix="workflow-reference-") as directory:
        engine = Engine(Path(directory)/"scenario.sqlite")
        principal = IDENTITIES["alpha-operator-demo"]
        steps = []
        checks = []

        def step(title, proposal=None, *, key="scenario-request", actor=principal, outcome="success", confirmation=False):
            start = perf_counter()
            try:
                if confirmation:
                    status, body = 201, engine.confirm(actor, Confirmation(cart_id="alpha-cart",confirmed=True))
                else:
                    typed = TypeAdapter(Proposal).validate_python(proposal)
                    status, body = engine.execute(actor,typed,key,outcome)
            except RuleError as error:
                status, body = error.status, {"error":error.code}
            steps.append({"title":title,"identity":f"{actor.tenant}/{actor.actor}","proposal":proposal or {"trusted_confirmation":True},
                          "http_status":status,"response":body,"duration_ms":round((perf_counter()-start)*1000,4)})
            return body

        def expect(name, actual, expected):
            checks.append({"name":name,"actual":actual,"expected":expected,"passed":actual==expected})

        add = {"tool":"add_item","arguments":{"cart_id":"alpha-cart","product_id":"coffee","quantity":2}}
        if case_id == "tenant-boundary":
            step("Propose a change outside the identity's tenant",{**add,"arguments":{**add["arguments"],"cart_id":"beta-cart"}})
            expect("Cross-tenant access returns not found",steps[-1]["http_status"],404)
            expect("Beta cart is unchanged",engine.state(IDENTITIES["beta-operator-demo"])["cart"]["quantity"],0)
        elif case_id == "read-only-identity":
            step("Propose a write with a read-only identity",add,actor=IDENTITIES["alpha-viewer-demo"])
            expect("Write permission is required",steps[-1]["http_status"],403)
        else:
            step("Validate the proposed item and use catalog pricing",add,key="scenario-add-0001")
            ticket = step("Receive a separate, explicit customer confirmation",confirmation=True)["confirmation_id"]
            checkout = {"tool":"checkout","arguments":{"cart_id":"alpha-cart","confirmation_id":ticket}}
            if case_id == "changed-cart":
                step("Change the cart after confirmation",{**add,"arguments":{**add["arguments"],"quantity":1}},key="scenario-add-0002")
                step("Reject checkout using the stale confirmation",checkout,key="scenario-checkout")
                expect("Stale confirmation is rejected",steps[-1]["http_status"],409)
            elif case_id == "uncertain-result":
                step("Persist an unknown downstream result",checkout,key="scenario-checkout",outcome="uncertain")
                step("Retry the same request without repeating the simulated gateway",checkout,key="scenario-checkout")
                step("Try a different key: the business operation still needs review",checkout,key="another-checkout")
                expect("Uncertainty remains explicit",steps[-1]["http_status"],202)
            else:
                order = step("Create one persisted order",checkout,key="scenario-checkout")["order"]
                if case_id == "repeated-request":
                    replay = step("Return the previously stored result",checkout,key="scenario-checkout")
                    expect("Replay returns the same order",replay["order"]["id"],order["id"])
                    expect("Replay is marked",replay["replayed"],True)
                expect("Total is calculated from the catalog",order["total_cents"],1200)

        state = engine.state(principal)
        completed = case_id in {"confirmed-order","repeated-request"}
        uncertain = case_id == "uncertain-result"
        expect("Persisted order count",len(state["orders"]),1 if completed else 0)
        expect("Simulated gateway attempts",state["simulated_gateway_attempts"],1 if completed or uncertain else 0)
        expect("Human-review queue count",len(state["handoffs"]),1 if uncertain else 0)
        return {**definition,"passed":all(c["passed"] for c in checks),"checks":checks,"steps":steps,
                "state":state,"live_model_calls":0,"provider_cost_usd":0,
                "measurement_scope":"Disposable SQLite fixture; scripted proposals; no model or external provider calls."}
