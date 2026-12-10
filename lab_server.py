"""Isolated synthetic book lab, manual model handoff."""
import os, sys, base64, hmac, subprocess
from pathlib import Path
from datetime import datetime, timezone
from fastapi import Request, Body
from fastapi.responses import PlainTextResponse, HTMLResponse
sys.path.insert(0, str(Path(__file__).parent / "scripts"))
import build_profile as bp
import app_ratings, my_ratings
from db import get_conn, init_db
from server import app
bp.PICK_COUNTS = {"book": 10}
bp.MIN_PICKS = 10
BOOKS = [
("The Forever War","Joe Haldeman",5),("Ender's Game","Orson Scott Card",5),("Red Rising","Pierce Brown",5),("Dune","Frank Herbert",5),("The Will of the Many","James Islington",5),("Dungeon Crawler Carl","Matt Dinniman",5),("All Systems Red","Martha Wells",5),("The Fellowship of the Ring","J. R. R. Tolkien",2),("A Game of Thrones","George R. R. Martin",2),
("The Shadow of What Was Lost","James Islington",None),("The Rage of Dragons","Evan Winter",None),("The Blade Itself","Joe Abercrombie",None),("Old Man's War","John Scalzi",None),("The Poppy War","R. F. Kuang",None),("The Way of Kings","Brandon Sanderson",None),("Unsouled","Will Wight",None),("Project Hail Mary","Andy Weir",None),("The Name of the Wind","Patrick Rothfuss",None),("Pride and Prejudice","Jane Austen",None),("The Notebook","Nicholas Sparks",None),("The Road","Cormac McCarthy",None),("The Three-Body Problem","Liu Cixin",None),("The Martian","Andy Weir",None)]
@app.middleware("http")
async def protect(request: Request, call_next):
    password = os.environ.get("OBS_LAB_PASSWORD")
    if not password:
        return PlainTextResponse("Lab authentication not configured", status_code=503)
    expected = "Basic " + base64.b64encode(("chapta:"+password).encode()).decode()
    if not hmac.compare_digest(request.headers.get("authorization",""), expected):
        return PlainTextResponse("Authentication required",status_code=401,headers={"WWW-Authenticate":'Basic realm="Chapta Lab"'})
    if "oracle" in request.url.path.lower():
        return PlainTextResponse("Disabled in evaluation",status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"]="no-store"
    return response
@app.on_event("startup")
def seed_lab():
    if os.environ.get('OBS_LAB_FIXTURES', '1') == '1':
        import load_fixtures, build_brain
        from db import DB_PATH
        marker = Path(DB_PATH).with_suffix('.fixtures-reset-v1')
        if not marker.exists():
            load_fixtures.load(reset=True)
            marker.touch()
        with get_conn() as c:
            app_ratings.init_table(c)
            my_ratings.init(c)
            c.commit()
        build_brain.DB_PATH = Path(DB_PATH)
        build_brain.build()
        rebuild()
        return
    with get_conn() as c:
        init_db(c)
        app_ratings.init_table(c)
        for i,(title,author,rating) in enumerate(BOOKS,1):
            key=f"lab:{i}"
            c.execute("INSERT OR IGNORE INTO media_items (id,media_type,title,author,source,source_id) VALUES (?,?,?,?,?,?)",(key,"book",title,author,"lab",str(i)))
            if rating is not None and not c.execute("SELECT 1 FROM user_interactions WHERE media_id=? AND source='lab'",(key,)).fetchone():
                c.execute("INSERT INTO user_interactions (media_id,interaction,rating,source) VALUES (?,?,?,?)",(key,"completed",rating,"lab"))
        my_ratings.init(c)
        c.commit()
    rebuild()
def rebuild():
    subprocess.run([sys.executable,"scripts/build_dashboard.py"],check=True)
@app.get("/lab/portrait",response_class=PlainTextResponse)
def portrait():
    with get_conn() as c:
        w,s=bp.load_works(c)
        return bp.SYSTEM+"\n\n"+bp._portrait_prompt(bp.measure(c),w,s)
@app.post("/lab/portrait")
def accept_portrait(raw: dict=Body(...)):
    with get_conn() as c:
        w,s=bp.load_works(c)
        p=bp._clean_portrait(raw,bp.measure(c),w,s)
        return {"profile":p,"picks_prompt":bp.SYSTEM+"\n\n"+bp._picks_prompt(p,bp.excluded_keys(c))}
@app.post("/lab/publish")
def publish_lab(raw: dict=Body(...)):
    with get_conn() as c:
        w,s=bp.load_works(c)
        p=bp._clean_portrait(raw["portrait"],bp.measure(c),w,s)
        picks=bp._clean_picks(raw["picks"],bp.excluded_keys(c))
        bp.publish(c,{"profile":p,"picks":picks,"generated_at":datetime.now(timezone.utc).isoformat()})
    rebuild()
    return {"published":len(picks)}
@app.get("/lab",response_class=HTMLResponse)
def lab():
    return """<h1>Observatory book evaluation</h1><p>Synthetic ratings only. No Claude call.</p><p><a href="/">Dashboard</a> | <a href="/lab/portrait">Original portrait prompt</a> | <a href="/docs">JSON handoff API</a></p>"""
