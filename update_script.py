import json
import re
from datetime import datetime
from pathlib import Path
import cloudscraper
from bs4 import BeautifulSoup

FILE_JSON = Path("estrazioni.json")

RUOTE_MAP = {
    "BARI": "Bari",
    "CAGLIARI": "Cagliari",
    "FIRENZE": "Firenze",
    "GENOVA": "Genova",
    "MILANO": "Milano",
    "NAPOLI": "Napoli",
    "PALERMO": "Palermo",
    "ROMA": "Roma",
    "TORINO": "Torino",
    "VENEZIA": "Venezia",
    "NAZIONALE": "Nazionale",
}

MESI = {
    "gennaio": "01",
    "febbraio": "02",
    "marzo": "03",
    "aprile": "04",
    "maggio": "05",
    "giugno": "06",
    "luglio": "07",
    "agosto": "08",
    "settembre": "09",
    "ottobre": "10",
    "novembre": "11",
    "dicembre": "12",
}


def _estrai_data(soup: BeautifulSoup) -> str | None:
    draw_title = soup.find("p", class_="drawTitle")
    if draw_title:
        testo_titolo = draw_title.get_text(" ", strip=True)
        print(f"Debug drawTitle: {testo_titolo}")
        match = re.search(
            r"(\d{1,2}\s+[a-zA-Zàèéìòù]+\s+\d{4})",
            testo_titolo,
            flags=re.IGNORECASE,
        )
        if match:
            parti = match.group(1).lower().split()
            giorno = parti[0].zfill(2)
            mese = MESI.get(parti[1])
            anno = parti[2]
            if mese:
                return f"{giorno}/{mese}/{anno}"

    # Fallback mirato su testo vicino a "estrazione" (evita date a caso nel footer)
    testo_pagina = soup.get_text(" ", strip=True)
    match_contesto = re.search(
        r"estrazion[ei][^\d]{0,30}(\d{2}/\d{2}/\d{4})",
        testo_pagina,
        flags=re.IGNORECASE,
    )
    if match_contesto:
        return match_contesto.group(1)

    return None


def _estrai_ruote(soup: BeautifulSoup) -> list[dict]:
    ruote_list = []
    viste = set()

    for ul in soup.find_all("ul", class_="ballRow"):
        # Prende solo i <li> diretti per evitare duplicati da <span> annidati
        lis = ul.find_all("li", recursive=False)
        elementi = [li.get_text(" ", strip=True) for li in lis if li.get_text(strip=True)]

        if len(elementi) < 6:
            continue

        nome_r = elementi[0].upper()
        # Estrae i numeri a 1-2 cifre mantenendo l'ordine e rimuovendo eventuali doppioni immediati
        numeri = []
        for elem in elementi[1:]:
            for token in re.findall(r"\b\d{1,2}\b", elem):
                val = str(int(token))
                if val not in numeri:
                    numeri.append(val)
                if len(numeri) == 5:
                    break
            if len(numeri) == 5:
                break

        if len(numeri) < 5:
            continue

        for chiave, nome_pulito in RUOTE_MAP.items():
            if chiave in nome_r and nome_pulito not in viste:
                viste.add(nome_pulito)
                ruote_list.append(
                    {
                        "Ruota": nome_pulito,
                        "N1": numeri[0],
                        "N2": numeri[1],
                        "N3": numeri[2],
                        "N4": numeri[3],
                        "N5": numeri[4],
                    }
                )
                break

    return ruote_list


def scarica_da_estrazionedellotto() -> dict | None:
    url = "https://www.estrazionedellotto.it/"
    scraper = cloudscraper.create_scraper(
        browser={"browser": "chrome", "platform": "windows", "desktop": True}
    )

    try:
        response = scraper.get(url, timeout=20)
        if response.status_code != 200:
            print(f"Errore HTTP: {response.status_code}")
            print(response.text[:300])
            return None

        soup = BeautifulSoup(response.text, "html.parser")
        data_estrazione = _estrai_data(soup)

        if not data_estrazione:
            print("Data dell'estrazione non trovata nell'HTML.")
            print("Anteprima HTML:", response.text[:300])
            return None

        ruote_list = _estrai_ruote(soup)
        if len(ruote_list) >= 10:
            print(f"Estratti recuperati per la data {data_estrazione} ({len(ruote_list)} ruote).")
            return {"Data": data_estrazione, "Ruote": ruote_list}

        print(f"Trovate solo {len(ruote_list)} ruote su 11.")
        return None

    except Exception as exc:
        print(f"Errore durante lo scraping: {exc}")
        return None


def carica_archivio(path: Path) -> list[dict]:
    if not path.exists():
        return []

    try:
        with path.open("r", encoding="utf-8") as f:
            dati = json.load(f)
        if isinstance(dati, list):
            return dati
        print("ATTENZIONE: estrazioni.json non contiene una lista. Backup non sovrascritto.")
        raise ValueError("Formato JSON non valido")
    except Exception as exc:
        print(f"ERRORE lettura {path}: {exc}")
        raise


def aggiorna_json() -> None:
    nuova_estrazione = scarica_da_estrazionedellotto()
    if not nuova_estrazione:
        print("CRITICO: Impossibile scaricare i dati dal sito.")
        raise SystemExit(1)

    archivio = carica_archivio(FILE_JSON)

    date_esistenti = {item.get("Data") for item in archivio if isinstance(item, dict)}
    if nuova_estrazione["Data"] in date_esistenti:
        print(f"Archivio già aggiornato all'estrazione del {nuova_estrazione['Data']}.")
        return

    dt_nuova = datetime.strptime(nuova_estrazione["Data"], "%d/%m/%Y")

    if archivio:
        ultimo = archivio[-1]
        dt_ultimo = datetime.strptime(ultimo["Data"], "%d/%m/%Y")
        ultimo_numero = int(ultimo.get("Numero", 0))
        numero_estrazione = 1 if dt_nuova.year != dt_ultimo.year else ultimo_numero + 1
    else:
        numero_estrazione = 1

    estrazione_finale = {
        "Data": nuova_estrazione["Data"],
        "Numero": numero_estrazione,
        "Ruote": nuova_estrazione["Ruote"],
    }

    archivio.append(estrazione_finale)

    # Scrittura atomica tramite file temporaneo per evitare JSON troncati
    tmp_path = FILE_JSON.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(archivio, f, indent=2, ensure_ascii=False)
    tmp_path.replace(FILE_JSON)

    print(f"COMPLETATO: Aggiunta estrazione del {nuova_estrazione['Data']} (N. {numero_estrazione})")


if __name__ == "__main__":
    aggiorna_json()
