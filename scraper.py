import json
import os
import re
import ssl
import time
import urllib.request
from bs4 import BeautifulSoup

MONTHS = {
    "enero": "01", "febrero": "02", "marzo": "03", "abril": "04",
    "mayo": "05", "junio": "06", "julio": "07", "agosto": "08",
    "septiembre": "09", "octubre": "10", "noviembre": "11", "diciembre": "12",
    "diciembe": "12", "setiembre": "09",
    "ene": "01", "feb": "02", "mar": "03", "abr": "04",
    "may": "05", "jun": "06", "jul": "07", "ago": "08",
    "sep": "09", "oct": "10", "nov": "11", "dic": "12",
}

TARGETS = [
    {"url": "https://bienestaranimal.utrera.org/category/perros-adopcion/", "species": "Canina"},
    {"url": "https://bienestaranimal.utrera.org/category/gatos-adopcion/", "species": "Felina"},
]


def parse_spanish_date(text):
    if not text:
        return "", "No especificada"
    clean = re.sub(r"\bde\b", " ", text.lower()).strip()

    slash = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", clean)
    if slash:
        d = slash.group(1).zfill(2)
        m = slash.group(2).zfill(2)
        y = "20" + slash.group(3) if len(slash.group(3)) == 2 else slash.group(3)
        return f"{y}-{m}-{d}", f"{d}/{m}/{y}"

    word = re.search(r"(\d{1,2})\s+([a-záéíóú]+)\s+(\d{4})", clean)
    if word:
        d = word.group(1).zfill(2)
        m_key = word.group(2)
        m = MONTHS.get(m_key) or MONTHS.get(m_key[:3], "01")
        y = word.group(3)
        return f"{y}-{m}-{d}", f"{d}/{m}/{y}"

    return "", text.strip()


def fetch_html(url):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-ES,es;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:
            return resp.read().decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"ERROR al descargar {url}: {e}")
        return None


def parse_block(text, default_species, page_num, img_url=""):
    id_match = re.search(r"N\.?[º°]?\s*([A-Za-z0-9\-]+)", text, re.IGNORECASE)
    if not id_match:
        return None

    animal_id = id_match.group(1).strip()

    pub_iso, pub_raw = "", "No detectada"
    pub_match = re.search(r"\|\s*([A-Za-z]{3}\s+\d{1,2},\s+\d{4})", text)
    if pub_match:
        parts = pub_match.group(1).replace(",", "").split()
        m = MONTHS.get(parts[0].lower(), "01")
        d = parts[1].zfill(2)
        y = parts[2]
        pub_iso, pub_raw = f"{y}-{m}-{d}", f"{d}/{m}/{y}"

    entry_match = re.search(
        r"ENTRADA[:\s]+(.+?)(?=Características|ESPECIE|$)", text, re.IGNORECASE
    )
    entry_iso, entry_raw = (
        parse_spanish_date(entry_match.group(1))
        if entry_match
        else ("", "No detectada")
    )

    sp_match = re.search(r"ESPECIE:\s*([A-ZÁÉÍÓÚ]+)", text, re.IGNORECASE)
    raw_sp = sp_match.group(1).upper() if sp_match else ""
    if "FELIN" in raw_sp:
        species = "Felina"
    elif "CANIN" in raw_sp:
        species = "Canina"
    else:
        species = default_species

    breed_m = re.search(r"RAZA:\s*(.+?)(?=EDAD:|SEXO:|COLOR:|De lunes|$)", text, re.IGNORECASE)
    age_m = re.search(r"EDAD:\s*(.+?)(?=SEXO:|COLOR:|De lunes|$)", text, re.IGNORECASE)
    sex_m = re.search(r"SEXO:\s*(.+?)(?=COLOR:|De lunes|$)", text, re.IGNORECASE)
    color_m = re.search(r"COLOR:\s*(.+?)(?=De lunes|Para más|$)", text, re.IGNORECASE)

    return {
        "id": animal_id,
        "species": species,
        "breed": breed_m.group(1).strip() if breed_m else "No especificada",
        "age": age_m.group(1).strip() if age_m else "No especificada",
        "sex": sex_m.group(1).strip() if sex_m else "No especificado",
        "color": color_m.group(1).strip() if color_m else "No especificado",
        "entryDate": entry_iso,
        "entryRaw": entry_raw,
        "pubDate": pub_iso,
        "pubRaw": pub_raw,
        "page": page_num,
        "image": img_url,
    }


def parse_articles(html, default_species, page_num):
    soup = BeautifulSoup(html, "html.parser")
    results = []

    articles = soup.find_all("article")
    if not articles:
        articles = soup.select(".post, .type-post, .et_pb_post")

    for article in articles:
        text = article.get_text(" ", strip=True)
        img_tag = article.find("img")
        img_url = img_tag["src"] if img_tag and img_tag.has_attr("src") else ""
        rec = parse_block(text, default_species, page_num, img_url)
        if rec:
            results.append(rec)

    # Respaldo por si el tema de WordPress no usa etiquetas <article>
    if not results:
        full_text = soup.get_text(" ", strip=True)
        chunks = re.split(r"¡Necesito un hogar!", full_text, flags=re.IGNORECASE)[1:]
        for chunk in chunks:
            rec = parse_block("¡Necesito un hogar! " + chunk[:1200], default_species, page_num)
            if rec:
                results.append(rec)

    return results


def main():
    all_records = []
    seen_keys = set()

    for target in TARGETS:
        page = 1
        while page <= 50:
            url = target["url"] if page == 1 else f"{target['url']}page/{page}/"
            print(f"Consultando {url} ...")
            html = fetch_html(url)
            if not html:
                print(f"Fin o bloqueo en {url}")
                break

            records = parse_articles(html, target["species"], page)
            print(f" -> Encontrados {len(records)} animales en página {page}")
            if not records:
                break

            for r in records:
                unique_key = f"{r['species']}_{r['id']}"
                if unique_key not in seen_keys:
                    seen_keys.add(unique_key)
                    all_records.append(r)

            page += 1
            time.sleep(1)

    print(f"TOTAL EXTRAÍDO: {len(all_records)} registros.")

    if len(all_records) > 0:
        with open("data.json", "w", encoding="utf-8") as f:
            json.dump(all_records, f, ensure_ascii=False, indent=2)
        print("Archivo data.json actualizado correctamente.")
    else:
        print("ATENCIÓN: 0 registros descargados (el servidor web bloqueó la petición desde GitHub Actions).")
        if not os.path.exists("data.json"):
            with open("data.json", "w", encoding="utf-8") as f:
                json.dump([], f)


if __name__ == "__main__":
    main()
