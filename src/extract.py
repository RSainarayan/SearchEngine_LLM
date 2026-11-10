"""LangChain chain #1: customer reply email -> CustomerPreferences.

    prompt | Gemini.with_structured_output(CustomerPreferences)

Run on its own to see what Gemini extracts from the sample replies:
    python -m src.extract
"""

import json

from langchain_core.prompts import ChatPromptTemplate

from .config import CACHE_DIR, load_config, load_orders, load_reply
from .llm import with_model_fallbacks
from .schemas import CustomerPreferences

QUESTIONS = """\
1. Is your address Residential or Business?
2. Do you have any preferred days for delivery?
3. Are there any days/times where you cannot accept delivery?
4. Is the driver able to leave the order somewhere on your property if you are not there?
   If so, can you give instructions of somewhere safe that the order can be left?
5. If delivery can be done after 5 pm, are you available?
6. Are you available on weekends?"""

SYSTEM_PROMPT = """You read customer replies for a local delivery company.
The company emailed the customer these questions:

{questions}

Extract the customer's answers into the requested structure.
Rules:
- Never guess. If a question is not answered, leave that field empty (null).
- Use 24-hour HH:MM times. "Mornings" means until 12:00, "afternoon" from 12:00.
- "I work 9 to 5 / not home during the day" on weekdays is an unavailable slot
  09:00-17:00 for each weekday mentioned.
- Leaving the parcel with reception, concierge or a neighbour counts as safe drop allowed.
- Set needs_clarification=true when any of the 6 questions is unanswered or vague,
  and say which ones in clarification_reason."""

_prompt = ChatPromptTemplate.from_messages(
    [
        ("system", SYSTEM_PROMPT),
        ("human", "Customer: {customer_name}\nAddress: {address}\n\nReply email:\n{reply}"),
    ]
).partial(questions=QUESTIONS)


def build_extraction_chain(cfg: dict):
    """prompt | Gemini (with fallback models) returning a CustomerPreferences object."""
    llm = with_model_fallbacks(
        cfg, temperature=0, wrap=lambda m: m.with_structured_output(CustomerPreferences)
    )
    return _prompt | llm


def no_reply_preferences(reason: str = "Customer has not replied yet.") -> CustomerPreferences:
    """Used when there is no usable reply: conservative defaults, flagged for follow-up."""
    return CustomerPreferences(
        address_type="Unknown", needs_clarification=True, clarification_reason=reason
    )


def extract_preferences(orders, cfg: dict, use_cache: bool = True,
                        verbose: bool = True) -> dict[str, CustomerPreferences]:
    """Extracts preferences for every order. Cached per order so re-runs are free."""
    cache_dir = CACHE_DIR / "extracted"
    cache_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, CustomerPreferences] = {}
    todo = []  # (order, reply) pairs that need Gemini

    for order in orders:
        reply = load_reply(order.order_id)
        if reply is None:
            results[order.order_id] = no_reply_preferences()
            continue
        cache_file = cache_dir / f"{order.order_id}.json"
        if use_cache and cache_file.exists():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("reply") == reply:  # re-extract if the email text changed
                results[order.order_id] = CustomerPreferences(**cached["preferences"])
                continue
        todo.append((order, reply))

    if todo:
        if verbose:
            print(f"Asking Gemini ({cfg['gemini_model']}) to read {len(todo)} replies, "
                  f"{cfg.get('gemini_concurrency', 5)} at a time...", flush=True)
        chain = build_extraction_chain(cfg)
        inputs = [{"customer_name": o.customer_name, "address": o.address, "reply": r}
                  for o, r in todo]
        # batch() sends several requests at once; return_exceptions keeps one failure
        # from stopping the rest.
        outputs = chain.batch(inputs, config={"max_concurrency": int(cfg.get("gemini_concurrency", 5))},
                              return_exceptions=True)
        for (order, reply), out in zip(todo, outputs):
            if isinstance(out, Exception):
                if verbose:
                    print(f"  {order.order_id} {order.customer_name}: FAILED ({str(out)[:120]})")
                results[order.order_id] = no_reply_preferences(
                    "Could not read the reply automatically (Gemini error). Check it manually.")
                continue
            if verbose:
                print(f"  {order.order_id} {order.customer_name}: done")
            (cache_dir / f"{order.order_id}.json").write_text(
                json.dumps({"reply": reply, "preferences": out.model_dump()}, indent=2),
                encoding="utf-8",
            )
            results[order.order_id] = out
    return results


if __name__ == "__main__":
    cfg = load_config()
    orders = load_orders()
    prefs = extract_preferences(orders, cfg)
    for order in orders:
        print(f"\n=== {order.order_id} {order.customer_name} ===")
        print(prefs[order.order_id].model_dump_json(indent=2))
