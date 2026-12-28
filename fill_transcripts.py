#!/usr/bin/env python3
"""
Fill the `transcript` column of transcripts.csv with FULL YouTube transcripts.

transcripts.csv columns: number,youtube_url,transcript
- transcript empty or NULL  -> fetch full transcript and fill it
- transcript already filled -> leave the row untouched
- fetch fails (no captions / blocked) -> leave as-is, next run retries

Caption choice: manual captions first (English preferred), otherwise
English auto-generated, otherwise the first available track.
No summary, no LLM, no API key.
"""
import csv
import os
import re
import sys
import tempfile
import time


def clean_snippets(snippets):
    lines = []
    for s in snippets:
        t = s.text if hasattr(s, "text") else s.get("text", "")
        t = t.replace("\n", " ")
        t = re.sub(r"\[[^\]]*\]", " ", t)  # [Music], [Applause], ...
        t = re.sub(r"\(\s*(music|applause|laughter)\s*\)", " ", t, flags=re.I)
        t = re.sub(r"^\s*\d{1,2}:\d{2}(:\d{2})?\s*", "", t)
        t = re.sub(r"[♪♫]+", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        if not t:
            continue
        if lines and t.lower() == lines[-1].lower():
            continue
        if lines and t.lower().startswith(lines[-1].lower() + " "):
            t = t[len(lines[-1]):].strip()
            if not t:
                continue
        lines.append(t)
    out = " ".join(lines)
    out = re.sub(r"\s+([,.!?;:])", r"\1", out)
    return re.sub(r"\s+", " ", out).strip()


def fetch_transcript(video_id):
    from youtube_transcript_api import YouTubeTranscriptApi

    api = YouTubeTranscriptApi()
    last_err = None
    for attempt in range(3):
        try:
            tracks = list(api.list(video_id))
            manual = [t for t in tracks if not t.is_generated]
            if manual:
                chosen = next(
                    (t for t in manual if t.language_code.startswith("en")), manual[0]
                )
            else:
                chosen = next(
                    (t for t in tracks if t.language_code.startswith("en")), tracks[0]
                )
            text = clean_snippets(list(chosen.fetch()))
            if not text:
                raise RuntimeError("empty transcript after cleaning")
            return text, chosen.language_code, chosen.is_generated
        except Exception as exc:  # retry transient blocks/errors
            last_err = exc
            time.sleep(4)
    raise last_err


def main(path="transcripts.csv"):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        rows = list(reader)

    filled = skipped = failed = 0
    for row in rows:
        num = (row.get("number") or "").strip()
        url = (row.get("youtube_url") or "").strip()
        current = (row.get("transcript") or "").strip()
        if not url:
            continue
        if current and current.upper() != "NULL":
            skipped += 1
            print(f"row {num}: already filled, leaving it")
            continue
        m = re.search(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/)([A-Za-z0-9_-]{11})", url)
        if not m:
            failed += 1
            print(f"row {num}: not a YouTube link: {url}", file=sys.stderr)
            continue
        try:
            text, lang, generated = fetch_transcript(m.group(1))
            row["transcript"] = text
            filled += 1
            print(f"row {num}: filled {len(text)} chars ({lang}, generated={generated})")
        except Exception as exc:
            failed += 1
            print(f"row {num}: FAILED -> {type(exc).__name__}: {exc}", file=sys.stderr)

    if filled:
        fd, tmp = tempfile.mkstemp(
            dir=os.path.dirname(os.path.abspath(path)), suffix=".csv"
        )
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, path)

    print(f"done: filled={filled} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "transcripts.csv")
