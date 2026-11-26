import os, re, json
from dotenv import load_dotenv
load_dotenv()
from typing import Literal
from openai import OpenAI


_client = OpenAI(
    api_key=os.environ["ZHIPU_API_KEY"],
    base_url=os.getenv("ZHIPU_BASE_URL", "https://api.greenpt.ai/v1"),
)

GREENPT_MODEL = "glm-5.3"

_INSTRUCTIE = {
    "json": "Antwoord uitsluitend met één geldig JSON-object. Geen uitleg buiten de JSON.",
    "html": ("Antwoord uitsluitend met geldige HTML (alleen de inhoud, zonder <html>, <head> of <body>). "
             "Gebruik bijvoorbeeld <h3>, <p>, <ul>, <table>. Geen Markdown en geen uitleg buiten de HTML."),
}


def vraag_greenpt(
    vraag: str,
    systeem: str = "",
    formaat: Literal["json", "html"] = "json",
    temperature: float = 0,
) -> dict | str:
    """Stuur een vraag naar GreenPT.
    formaat='json' → antwoord als dict;  formaat='html' → antwoord als HTML-string."""
    if formaat not in _INSTRUCTIE:
        raise ValueError(f"formaat moet 'json' of 'html' zijn, niet {formaat!r}")

    antwoord = _client.chat.completions.create(
        model=GREENPT_MODEL,
        messages=[
            {"role": "system", "content": (systeem + "\n\n" + _INSTRUCTIE[formaat]).strip()},
            {"role": "user", "content": vraag},
        ],
        # json_object dwingt geldige JSON af; voor HTML is er geen apart formaat (gewone tekst)
        response_format={"type": "json_object"},
        temperature=temperature,
    )

    tekst = (antwoord.choices[0].message.content or "").strip()
    tekst = re.sub(rf"^```(?:{formaat})?\s*|\s*```$", "", tekst)   # eventuele ```json / ```html weghalen

    if formaat == "json":
        if not tekst:
            raise ValueError("Leeg antwoord van GreenPT")
        return json.loads(tekst)
    return tekst