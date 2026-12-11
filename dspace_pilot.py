import os
import re
import json
import requests
from pypdf import PdfReader
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse

# ==========================================
# CONFIGURATION
# ==========================================
START_URL = "http://dspace.amritanet.edu:8080/xmlui/handle/123456789/151"
MAX_DOWNLOADS = 20  # Change to None when you want to download everything
DOWNLOAD_DIR = "downloads"
METADATA_FILE = "metadata.json"

os.makedirs(DOWNLOAD_DIR, exist_ok=True)


# ==========================================
# 1. METADATA & PDF HELPERS
# ==========================================
def parse_academic_metadata(text: str) -> dict:
    course_match = re.search(r"\b([0-9]{2}[A-Z]{2,4}[0-9]{3})\b", text, re.IGNORECASE)
    year_match = re.search(r"\b(20[0-2][0-9])\b", text)
    sem_match = re.search(r"\b(?:sem(?:ester)?\s*[-:]?\s*|S)([1-8])\b", text, re.IGNORECASE)

    exam_type = None
    lower_text = text.lower()
    if any(k in lower_text for k in ["p1", "periodical 1", "first assessment", "mid 1"]):
        exam_type = "first_assessment"
    elif any(k in lower_text for k in ["p2", "periodical 2", "second assessment", "mid 2"]):
        exam_type = "second_assessment"
    elif any(k in lower_text for k in ["end sem", "regular", "final"]):
        exam_type = "regular"
    elif any(k in lower_text for k in ["supplementary", "arrear", "makeup"]):
        exam_type = "supplementary"

    return {
        "course_code": course_match.group(1).upper() if course_match else None,
        "semester": int(sem_match.group(1)) if sem_match else None,
        "exam_type": exam_type,
        "exam_year": int(year_match.group(1)) if year_match else None,
    }


def inspect_pdf(file_path: str) -> tuple[int | None, str]:
    try:
        reader = PdfReader(file_path)
        return len(reader.pages), "success"
    except Exception:
        return None, "failed"


# ==========================================
# 2. DSPACE XMLUI CRAWLER FUNCTIONS
# ==========================================
def crawl_dspace(url: str, session: requests.Session, visited=None) -> list[dict]:
    if visited is None:
        visited = set()

    if url in visited:
        return []
    visited.add(url)

    print(f"Scanning: {url}")
    resp = session.get(url, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    collections = []

    if soup.find(id="aspect_artifactbrowser_CollectionViewer_div_collection-home"):
        col_id = url.split("/handle/")[-1].strip("/")
        h1 = soup.find("h1")
        title = h1.get_text(strip=True) if h1 else col_id
        collections.append({"id": col_id, "name": title, "url": url})
        return collections

    community_div = soup.find(id="aspect_artifactbrowser_CommunityViewer_div_community-home")
    if community_div:
        for a in community_div.select("a[href*='/handle/']"):
            next_url = urljoin(url, a["href"]).split("?")[0]
            collections.extend(crawl_dspace(next_url, session, visited))

    return collections


def get_all_items_in_collection(collection_url: str, session: requests.Session) -> list[str]:
    item_urls = []
    next_page = f"{collection_url.rstrip('/')}/browse?type=dateissued"

    while next_page:
        resp = session.get(next_page, timeout=30)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        for a in soup.select("div.artifact-title a[href*='/handle/'], ul.ds-artifact-list a[href*='/handle/']"):
            full_url = urljoin(next_page, a["href"]).split("?")[0]
            if full_url not in item_urls:
                item_urls.append(full_url)

        next_link = soup.select_one("a.next-page-link")
        next_page = urljoin(next_page, next_link["href"]) if next_link else None

    return item_urls


def get_bitstreams_from_item(item_url: str, session: requests.Session) -> list[dict]:
    resp = session.get(item_url, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    h1 = soup.find("h1")
    item_title = h1.get_text(strip=True) if h1 else ""

    bitstreams = []
    seen = set()
    for a in soup.select("a[href*='/bitstream/']"):
        pdf_url = urljoin(item_url, a["href"])
        if pdf_url in seen:
            continue
        seen.add(pdf_url)

        path_parts = urlparse(pdf_url).path.strip("/").split("/")
        filename = path_parts[-1]
        handle_part = "_".join(path_parts[-3:-1])
        bitstream_id = f"{handle_part}_{os.path.splitext(filename)[0]}"

        bitstreams.append({
            "title": item_title,
            "pdf_url": pdf_url,
            "bitstream_id": bitstream_id,
            "filename": filename,
        })

    return bitstreams


# ==========================================
# 3. MAIN EXECUTION
# ==========================================
if __name__ == "__main__":
    session = requests.Session()
    all_records = []
    downloaded_count = 0
    stop_early = False

    print("1. Discovering collections...")
    collections = crawl_dspace(START_URL, session)
    print(f"Found {len(collections)} collections.")

    for col in collections:
        if stop_early:
            break

        collection_id = col["id"]
        collection_name = col["name"]
        print(f"\nScraping collection: {collection_name} ({collection_id})")

        item_urls = get_all_items_in_collection(col["url"], session)
        print(f"  Found {len(item_urls)} items.")

        for item_url in item_urls:
            if stop_early:
                break

            try:
                bitstreams = get_bitstreams_from_item(item_url, session)
            except Exception as e:
                print(f"  Failed to open item {item_url}: {e}")
                continue

            for item in bitstreams:
                if MAX_DOWNLOADS is not None and downloaded_count >= MAX_DOWNLOADS:
                    stop_early = True
                    break

                item_title = item["title"]
                bitstream_url = item["pdf_url"]
                bitstream_id = item["bitstream_id"]
                safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", f"{bitstream_id}.pdf")
                local_path = os.path.join(DOWNLOAD_DIR, safe_name)

                record = {
                    "collection_id": collection_id,
                    "collection_name": collection_name,
                    "bitstream_id": bitstream_id,
                    "file_size": None,
                    "content_type": None,
                    "download_status": "failed",
                    "page_count": None,
                    "extraction_status": "not_attempted",
                    **parse_academic_metadata(f"{item_title} {item['filename']} {collection_name}"),
                }

                try:
                    response = session.get(bitstream_url, timeout=30)
                    response.raise_for_status()

                    record["content_type"] = response.headers.get("Content-Type", "").split(";")[0].strip()
                    record["file_size"] = len(response.content)

                    if record["content_type"] == "application/pdf":
                        with open(local_path, "wb") as f:
                            f.write(response.content)
                        record["download_status"] = "success"
                        record["page_count"], record["extraction_status"] = inspect_pdf(local_path)
                        downloaded_count += 1
                        print(f"  [{downloaded_count}/{MAX_DOWNLOADS}] Saved {safe_name} ({record['page_count']} pages)")
                    else:
                        record["download_status"] = "skipped_non_pdf"
                except Exception as e:
                    print(f"  Download failed for {bitstream_id}: {e}")
                    record["download_status"] = "failed"

                all_records.append(record)

                # Save live after every file so metadata.json is always populated
                with open(METADATA_FILE, "w", encoding="utf-8") as f:
                    json.dump(all_records, f, indent=2)

    print(f"\nDone! Saved {len(all_records)} records to {METADATA_FILE}")