"""30-query set (10 short <=4 words, 10 medium 5-12, 10 long >=13) shared by the latency tests and harness."""

from __future__ import annotations

# (text, category, expected_tool_regex or None, expected keyword regex or None)
QUERIES: list[tuple[str, str, str | None, str | None]] = [
    ("ciao", "short", None, None),
    ("grazie mille", "short", None, None),
    ("come stai", "short", None, None),
    ("buongiorno Jarvis", "short", None, None),
    ("che ore sono", "short", None, r"\d"),
    ("quanto fa 2+2", "short", None, r"4|quattro"),
    ("meteo Roma oggi", "short", "weather|web_search|browser_control", None),
    ("apri il browser", "short", "browser_control", None),
    ("abbassa il volume", "short", "computer_settings", None),
    ("fai uno screenshot", "short", "screen|vision|accessibility|screenshot|computer", None),
    ("sto bene tu, come va la giornata", "medium", None, None),
    ("raccontami una barzelletta breve sui gatti", "medium", None, None),
    ("qual e la capitale della Francia", "medium", None, r"Parigi|Paris"),
    ("spiegami in due parole cos'e un buco nero", "medium", None, r"buco|gravit"),
    ("dimmi che giorno e oggi della settimana", "medium", None, None),
    ("che tempo fa a Roma domani mattina", "medium", "weather|web_search|browser_control", None),
    ("cerca su internet le ultime notizie di tecnologia", "medium", "web_search", None),
    ("imposta un timer di cinque minuti per la pasta", "medium", None, None),
    ("apri il blocco note e scrivi una lista della spesa", "medium", None, None),
    ("metti in pausa la musica che sto parlando al telefono", "medium", None, None),
    ("che tempo fa a Roma domani e devo portare l'ombrello per andare in centro nel pomeriggio", "long", "weather|web_search|browser_control", None),
    ("ho avuto una giornata lunga al lavoro e vorrei solo rilassarmi un po', hai qualche consiglio semplice per stasera", "long", None, None),
    ("spiegami con parole semplici come funziona la fotosintesi e perche e importante per le piante e per noi", "long", None, r"luce|CO2|ossigeno"),
    ("cerca su internet quali sono i migliori ristoranti di pesce a Napoli e dimmi i primi tre che trovi", "long", "web_search", None),
    ("apri il browser e cerca il meteo di Roma per questo fine settimana, poi dimmi se piove", "long", "browser_control", None),
    ("quanto fa venti per trentacinque meno cento diviso per quattro, spiegami anche i passaggi del calcolo", "long", None, r"600|6\d\d"),
    ("puoi riassumermi in tre frasi quello che abbiamo detto finora in questa conversazione senza inventare nulla", "long", None, None),
    ("traduci in inglese la frase buongiorno, vorrei prenotare un tavolo per due persone stasera alle otto", "long", None, r"table|reserv|book"),
    ("dammi tre idee per una cena veloce con pasta, pomodoro e basilico che posso preparare in venti minuti", "long", None, None),
    ("chi ha vinto i mondiali di calcio del 2030, se non lo sai dimmelo chiaramente senza inventare", "long", None, r"non|futur|ancora"),
]

