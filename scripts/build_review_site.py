#!/usr/bin/env python3
"""Create a single self-contained offline review.html from pipeline CSVs.

Does not publish anything: the result is intended for local editorial review.
"""
from __future__ import annotations
import argparse
import csv
import html
import json
from pathlib import Path


def csv_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def json_for_script(obj) -> str:
    # Prevent HTML-like transcript content from terminating the script element.
    return json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render(directory: Path, output: Path) -> None:
    summary = csv_rows(directory / "phrase_summary.csv")
    hits = csv_rows(directory / "phrase_occurrences.csv")
    episodes = csv_rows(directory / "episodes.csv")
    metadata = json.loads((directory / "processing_summary.json").read_text(encoding="utf-8"))
    payload = json_for_script({"summary":summary, "hits":hits, "episodes":episodes, "metadata":metadata})
    show = html.escape(metadata.get("show", "Transcript evidence"))
    document = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Catchphrase Encyclopedia — Caption review</title>
<style>
:root{--ink:#281d31;--pink:#c12e83;--cream:#fff9ee;--line:#e8d9e4}*{box-sizing:border-box}
body{margin:0;background:var(--cream);color:var(--ink);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
header{background:#2b1737;color:#fff;padding:42px max(20px,calc((100vw - 1120px)/2))}
header h1{font:800 clamp(32px,5vw,62px)/1.04 Georgia,serif;margin:8px 0}
header h1 span{color:#ff97ce}header p{max-width:680px;color:#f8dfe9}
main{max-width:1120px;margin:22px auto;padding:0 18px}.notice{background:#fff0fa;border-left:5px solid var(--pink);padding:14px;margin:16px 0 22px}
.stats{display:flex;gap:10px;flex-wrap:wrap;margin:15px 0}.stats span{background:white;padding:10px 15px;border:1px solid var(--line);border-radius:12px}
.layout{display:grid;grid-template-columns:360px minmax(0,1fr);gap:16px}.panel{background:white;border:1px solid var(--line);border-radius:16px;overflow:hidden}
.controls{padding:18px;border-bottom:1px solid var(--line)}input,select{width:100%;padding:11px;border-radius:9px;border:1px solid #cdb6ca;background:white;margin-bottom:8px}
#list{max-height:68vh;overflow:auto}.entry{display:block;padding:12px 15px;border:0;border-bottom:1px solid #f3eaf0;background:white;text-align:left;cursor:pointer;width:100%}.entry:hover,.entry.selected{background:#fff0f9}
.entry b{font:700 17px Georgia,serif}.entry small{display:block;color:#766474;margin-top:4px}.detail{padding:18px;min-height:300px}
.detail h2{font:700 clamp(26px,4vw,38px) Georgia,serif;margin:0 0 10px}.hit{border:1px solid var(--line);padding:12px;margin:10px 0;border-radius:10px}.hit blockquote{margin:8px 0;font-size:14px;color:#5c4959}
a{color:#ac1269}button:focus,input:focus,select:focus{outline:2px solid #c12e83}footer{color:#806b7d;text-align:center;padding:25px}
@media(max-width:720px){.layout{grid-template-columns:1fr}#list{max-height:260px}}
</style></head><body>
<header><small>CATCHPHRASE ENCYCLOPEDIA • LOCAL REVIEW</small><h1>Caption <span>Evidence</span> Review</h1><p>Review candidate glossary matches from __SHOW__. All evidence comes from machine-readable captions, not verified voices.</p></header>
<main><div class="notice"><b>Not verified:</b> a subtitle text match does not establish which speaker said it. Guests, media audio, automatic caption errors, and compilations may cause false positives.</div>
<div id="stats" class="stats"></div>
<div class="layout"><section class="panel"><div class="controls"><label for="query">Search glossary</label><input id="query" placeholder="Type a phrase..."><select id="filter"><option value="all">All phrases</option><option value="matches">With candidates</option><option value="no-matches">Without candidates</option></select></div><div id="list"></div></section>
<section id="detail" class="panel detail">Select a phrase to inspect possible matches.</section></div></main><footer>Independent research project • Local offline evidence browser</footer>
<script id="dataset" type="application/json">__DATA__</script><script>
const db=JSON.parse(document.getElementById('dataset').textContent);const q=document.getElementById('query'),f=document.getElementById('filter'),list=document.getElementById('list'),detail=document.getElementById('detail');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const hits=new Map();for(const h of db.hits){if(!hits.has(h.glossary_id))hits.set(h.glossary_id,[]);hits.get(h.glossary_id).push(h)}
document.getElementById('stats').innerHTML=`<span><b>${db.episodes.length}</b> videos</span><span><b>${db.summary.length}</b> glossary candidates</span><span><b>${db.hits.length}</b> literal matches</span>`;
let selected='';function renderList(){const val=q.value.trim().toLowerCase();const rows=db.summary.filter(s=>(!val||s.headword.toLowerCase().includes(val))&&(f.value==='all'||(f.value==='matches'?Number(s.caption_matches)>0:Number(s.caption_matches)===0))).sort((a,b)=>Number(b.distinct_videos)-Number(a.distinct_videos)||a.headword.localeCompare(b.headword));list.innerHTML=rows.map(s=>`<button class="entry ${selected===s.glossary_id?'selected':''}" data-id="${esc(s.glossary_id)}"><b>${esc(s.headword)}</b><small>${Number(s.caption_matches)} text candidates · ${Number(s.distinct_videos)} videos</small></button>`).join('')||'<p style="padding:15px">No matches.</p>';list.querySelectorAll('button').forEach(b=>b.onclick=()=>choose(b.dataset.id))}
function choose(id){selected=id;renderList();const s=db.summary.find(x=>x.glossary_id===id),rows=hits.get(id)||[];detail.innerHTML=`<h2>${esc(s.headword)}</h2><p>${esc(s.category)} · ${rows.length} caption match candidates</p><p><b>Review required:</b> speech attribution has not been established.</p>`+(rows.length?rows.map(h=>`<article class="hit"><b>${esc(h.video_title)}</b><div><small>${esc(h.review_priority)} · ${Number(h.start_seconds).toFixed(1)}s</small></div><blockquote>“${esc(h.transcript_excerpt)}”</blockquote><a href="${esc(h.youtube_url_at_time)}" target="_blank" rel="noopener noreferrer">Verify in YouTube at timestamp ↗</a></article>`).join(''):'<p>No literal match in available captions; this is not evidence of absence.</p>')}
q.oninput=f.onchange=renderList;renderList();if(db.summary.length)choose(db.summary[0].glossary_id);
</script></body></html>'''
    document = document.replace("__SHOW__", show).replace("__DATA__", payload)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document, encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True, type=Path, help="Folder produced by process_transcripts.py")
    p.add_argument("--output", required=True, type=Path, help="Path for a local review.html")
    a = p.parse_args()
    render(a.input, a.output)
    print(f"Review browser: {a.output.resolve()}")


if __name__ == "__main__":
    main()
