"""LangChain chain #2: drafts the confirmation email for each scheduled customer.

    prompt | Gemini | StrOutputParser

Drafts are saved to outputs/emails/. Nothing is sent.
"""

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from .llm import with_model_fallbacks

_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You write short, friendly delivery confirmation emails for a local delivery "
            "company. Sign off as Jenny. Plain text only, no subject line, under 120 words. "
            "Do not invent details that are not given.",
        ),
        (
            "human",
            "Customer name: {customer_name}\n"
            "Delivery address: {address}\n"
            "Delivery date: {date}\n"
            "Expected arrival window: {window}\n"
            "Safe drop: {safe_drop}\n"
            "Ask them to reply if this time no longer suits.",
        ),
    ]
)


def build_confirmation_chain(cfg: dict):
    chain = _prompt | with_model_fallbacks(cfg, temperature=0.3) | StrOutputParser()
    return chain.with_config(run_name="Draft confirmation email")
