"""Tiny settings web UI served on the LAN (http://<pi>:8080).

Mirrors the mockup's control panel: heading, field of view, range,
max aircraft, flight search and label toggle. Changes apply live and
persist to config.yaml.
"""
from __future__ import annotations

import logging
import threading

from flask import Flask, jsonify, request

from config import Settings

log = logging.getLogger("skyframe.web")

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Skyframe</title><style>
body{background:#0b0b0b;color:#d7d7d7;font-family:system-ui,sans-serif;
     max-width:480px;margin:2rem auto;padding:0 1rem}
h1{font-size:18px;color:#00e676;font-weight:500}
.row{display:flex;align-items:center;gap:12px;margin:14px 0}
label{width:120px;font-size:14px;color:#9a9a9a}
input[type=range]{flex:1;accent-color:#00e676}
input[type=text]{flex:1;background:#161616;border:1px solid #2c2c2c;
     color:#d7d7d7;padding:6px 8px;border-radius:6px;font-family:monospace}
output{font-family:monospace;min-width:56px;text-align:right;font-size:14px}
</style></head><body>
<h1>Skyframe settings</h1>
<div class="row"><label>Facing direction</label>
  <input type="range" id="heading_deg" min="0" max="359" step="1">
  <output id="o_heading_deg"></output></div>
<div class="row"><label>Field of view</label>
  <input type="range" id="fov_deg" min="35" max="100" step="1">
  <output id="o_fov_deg"></output></div>
<div class="row"><label>Max range</label>
  <input type="range" id="range_km" min="20" max="300" step="1">
  <output id="o_range_km"></output></div>
<div class="row"><label>Max aircraft</label>
  <input type="range" id="max_aircraft" min="1" max="30" step="1">
  <output id="o_max_aircraft"></output></div>
<div class="row"><label>Find flight</label>
  <input type="text" id="search" placeholder="DLH123"></div>
<div class="row"><label>Labels</label>
  <input type="checkbox" id="labels"></div>
<script>
const keys=["heading_deg","fov_deg","range_km","max_aircraft","search","labels"];
async function load(){
  const s=await (await fetch("/api/settings")).json();
  for(const k of keys){
    const el=document.getElementById(k);
    if(el.type==="checkbox"){el.checked=!!s[k];}
    else{el.value=s[k];}
    const o=document.getElementById("o_"+k); if(o)o.textContent=s[k];
  }
}
let timer=null;
function push(k,v){
  clearTimeout(timer);
  timer=setTimeout(()=>fetch("/api/settings",{method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({[k]:v})}),150);
}
for(const k of keys){
  const el=document.getElementById(k);
  el.addEventListener("input",()=>{
    const v=el.type==="checkbox"?el.checked:el.value;
    const o=document.getElementById("o_"+k); if(o)o.textContent=v;
    push(k,v);
  });
}
load();
</script></body></html>"""


def start_webui(settings: Settings, port: int):
    app = Flask("skyframe")

    @app.get("/")
    def index():
        return PAGE

    @app.get("/api/settings")
    def get_settings():
        return jsonify(settings.display())

    @app.post("/api/settings")
    def post_settings():
        applied = settings.update_display(request.get_json(force=True) or {})
        return jsonify(applied)

    thread = threading.Thread(
        target=lambda: app.run(host="0.0.0.0", port=port,
                               debug=False, use_reloader=False),
        daemon=True)
    thread.start()
    log.info("settings UI on port %s", port)
