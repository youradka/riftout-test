import os
import mysql.connector
from flask import Flask, request, render_template, flash, redirect, url_for, session, jsonify, g
import urllib.request
import urllib.parse
import urllib.error
import json
import base64
from datetime import datetime
import ssl

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "nejaky_tajny_kluc")


def get_db():
    if "db" not in g:
        g.db = mysql.connector.connect(
            host=os.environ.get("DB_HOST", "localhost"),
            user=os.environ.get("DB_USER", "root"),
            password=os.environ.get("DB_PASSWORD", "12345"),
            database=os.environ.get("DB_NAME", "maturitna_praca"),
        )
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# zmena pagu

@app.route('/homepage')
def homepage():
    return render_template("home.html")


@app.route('/')
def index():
    return redirect(url_for('homepage'))


@app.route('/signup')
def signup():
    return render_template("signup.html")

# registrácia a prihlásenie page logika

@app.route('/add_user', methods=["GET", "POST"])
def add_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        displayname = request.form.get("displayname", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")
        kodik = request.form.get("kodik", "").strip()

        if not displayname:
            displayname = username

        if password != password_confirm:
            flash("Heslá sa nezhodujú!", "error")
            return redirect(url_for('signup'))

        if kodik == "000000":
            typ = "admin"
        elif kodik == "111111":
            typ = "editor"
        else:
            typ = "uzivatel"

        with open("static/obrazky/default.jpg", "rb") as f:
            default_data = f.read()

        cursor = get_db().cursor(buffered=True)
        try:
            sql = """
                INSERT INTO users (username, displayname, heslo, email, picture, typ, upozornenia)
                VALUES (%s, %s, %s, %s, %s, %s, 0)
            """
            values = (username, displayname, password, email, default_data, typ)
            cursor.execute(sql, values)
            get_db().commit()

            # Automatické prihlásenie hneď po úspešnej registrácii
            session["username"] = username

            flash(f"Registrácia prebehla úspešne! Si prihlásená ako {displayname} ({typ}).", "success")
            return redirect(url_for('forum'))

        except mysql.connector.IntegrityError:
            flash("Používateľ s týmto menom alebo emailom už existuje!", "error")
            return redirect(url_for('signup'))
        finally:
            cursor.close()

    return render_template("signup.html")


@app.route('/login', methods=["GET", "POST"])
@app.route('/login_user', methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        sql = "SELECT username FROM users WHERE (username=%s OR email=%s) AND heslo=%s"
        values = (username, username, password)

        cursor = get_db().cursor(buffered=True)
        cursor.execute(sql, values)
        user = cursor.fetchone()
        cursor.close()

        if user:
            session["username"] = user[0]
            return redirect(url_for('forum'))
        else:
            flash("Nesprávne meno alebo heslo!", "error")
            return render_template("login.html")

    # Ak používateľ len otvorí stránku (metóda GET), zobrazí sa mu prihlasovací formulár
    return render_template("login.html")

@app.route('/logout', methods=["GET", "POST"])
def logout():
    session.pop('username', None)
    flash("Úspešne si sa odhlásila.", "success")
    return redirect(url_for('forum'))

@app.context_processor
def inject_user():
    profile_pic = None
    logged_in = False
    user_typ = None
    display_name = None

    if "username" in session:
        logged_in = True
        sql = "SELECT picture, typ, displayname FROM users WHERE username=%s"
        cursor = get_db().cursor(buffered=True)
        cursor.execute(sql, (session["username"],))
        user_data = cursor.fetchone()
        cursor.close()

        if user_data:
            if user_data[0]:
                profile_pic = base64.b64encode(user_data[0]).decode("utf-8")
            user_typ = str(user_data[1]).strip().lower() if user_data[1] else "uzivatel"
            display_name = user_data[2] if user_data[2] else session["username"]

    return dict(
        logged_in=logged_in,
        profile_pic=profile_pic,
        user_typ=user_typ,
        display_name=display_name
    )

# tento je editor na  profil nie ten panel

@app.route('/editor')
def editor():
    if "username" not in session:
        flash("Pre úpravu profilu sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    return render_template("editor.html")


@app.route('/update_profile_pic', methods=["POST"])
def update_profile_pic():
    if "username" not in session:
        return redirect(url_for('login'))

    file = request.files.get("profile-pic")

    if file and file.filename != '':
        file_data = file.read()
        sql = "UPDATE users SET picture = %s WHERE username = %s"
        values = (file_data, session["username"])

        cursor = get_db().cursor(buffered=True)
        cursor.execute(sql, values)
        get_db().commit()
        cursor.close()

        flash("Profilová fotka bola úspešne zmenená!", "success")
    else:
        flash("Nevybrala si žiadny súbor.", "error")

    return redirect(url_for('editor'))


# --- FÓRUM (PRÍSPEVKY A KOMENTÁRE) ---

@app.route('/forum')
def forum():
    cursor = get_db().cursor(buffered=True)
    # Vytiahneme všetky príspevky z databázy (najnovšie prvé)
    cursor.execute("SELECT idposty, nazov, obsah, plikes, pdatum, users_username FROM posty ORDER BY pdatum DESC")
    posts_data = cursor.fetchall()

    posts = []
    for p in posts_data:
        post = {
            'idposty': p[0],
            'nazov': p[1],
            'obsah': p[2],
            'plikes': p[3],
            'pdatum': p[4],
            'autor': p[5],
            'komentare': []
        }

        # Vytiahneme komentáre priradené k tomuto príspevku (PRIDANÉ idkomenty)
        sql_komenty = "SELECT idkomenty, users_username, kobsah, kdatum FROM komenty WHERE posty_idposty = %s ORDER BY kdatum ASC"
        cursor.execute(sql_komenty, (post['idposty'],))
        komenty_data = cursor.fetchall()

        for k in komenty_data:
            post['komentare'].append({
                'idkomenty': k[0],  # Uložíme si ID komentára pre funkciu vymazania
                'autor': k[1],
                'obsah': k[2],
                'datum': k[3]
            })

        posts.append(post)

    cursor.close()
    return render_template("forum.html", posts=posts)


@app.route('/pridaj_prispevok', methods=["POST"])
def pridaj_prispevok():
    if "username" not in session:
        flash("Pre pridanie príspevku sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    nazov = request.form.get("nazov")
    obsah = request.form.get("obsah")
    autor = session["username"]

    aktualny_cas = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    sql = "INSERT INTO posty (nazov, obsah, plikes, users_username, pdatum) VALUES (%s, %s, 0, %s, %s)"

    cursor = get_db().cursor(buffered=True)
    cursor.execute(sql, (nazov, obsah, autor, aktualny_cas))
    get_db().commit()
    cursor.close()

    flash("Príspevok bol úspešne pridaný!", "success")
    return redirect(url_for('forum'))


@app.route('/pridaj_komentar/<int:idposty>', methods=["POST"])
def pridaj_komentar(idposty):
    if "username" not in session:
        flash("Pre pridanie komentára sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    kobsah = request.form.get("kobsah")
    autor = session["username"]

    aktualny_cas = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    sql = "INSERT INTO komenty (kobsah, posty_idposty, users_username, kdatum) VALUES (%s, %s, %s, %s)"

    cursor = get_db().cursor(buffered=True)
    cursor.execute(sql, (kobsah, idposty, autor, aktualny_cas))
    get_db().commit()
    cursor.close()

    return redirect(url_for('forum'))


@app.route('/vymaz_prispevok/<int:idposty>', methods=["POST"])
def vymaz_prispevok(idposty):
    # Overíme, či je používateľ prihlásený
    if "username" not in session:
        flash("Na vymazanie príspevku sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    aktualny_pouzivatel = session["username"]

    cursor = get_db().cursor(buffered=True)
    # Zistíme, kto je autorom tohto príspevku
    cursor.execute("SELECT users_username FROM posty WHERE idposty = %s", (idposty,))
    post = cursor.fetchone()

    if post and (post[0] == aktualny_pouzivatel or get_current_user_typ() == "admin" or aktualny_pouzivatel == "admin"):
        # NAJPRV vymažeme všetky komentáre, ktoré patria k tomuto príspevku
        cursor.execute("DELETE FROM komenty WHERE posty_idposty = %s", (idposty,))

        # POTOM vymažeme samotný príspevok
        cursor.execute("DELETE FROM posty WHERE idposty = %s", (idposty,))

        get_db().commit()
        flash("Príspevok bol úspešne vymazaný.", "success")
    else:
        # Ak sa niekto snaží vymazať cudzí príspevok
        flash("Tento príspevok nemôžeš vymazať, pretože nie si jeho autorom.", "error")

    cursor.close()
    # Po úspešnom vymazaní (alebo chybe) obnovíme stránku fóra
    return redirect(url_for('forum'))


# logika hlasovania T-T
@app.route('/hlasuj/<int:idposty>/<akcia>', methods=["POST"])
def hlasuj(idposty, akcia):
    if "username" not in session:
        flash("Pre hlasovanie sa musíš prihlásiť.", "error")
        return redirect(url_for('forum'))

    aktualny_pouzivatel = session["username"]

    cursor = get_db().cursor(buffered=True)
    cursor.execute("SELECT users_username FROM posty WHERE idposty = %s", (idposty,))
    post = cursor.fetchone()

    if post and post[0] == aktualny_pouzivatel:
        cursor.close()
        flash("Nemôžeš hlasovať za svoj vlastný príspevok!", "error")
        return redirect(url_for('forum'))

    sql_kontrola = "SELECT hlasoval FROM hlasovania WHERE posty_idposty = %s AND users_username = %s"
    cursor.execute(sql_kontrola, (idposty, aktualny_pouzivatel))
    uz_hlasoval = cursor.fetchone()
    if not uz_hlasoval:
        dotaz = "Insert into hlasovania (posty_idposty, users_username, hlasoval) values (%s , %s, 0) "
        cursor.execute(dotaz, (idposty, aktualny_pouzivatel))
        get_db().commit()
        sql_kontrola = "SELECT hlasoval FROM hlasovania WHERE posty_idposty = %s AND users_username = %s"
        cursor.execute(sql_kontrola, (idposty, aktualny_pouzivatel))
        uz_hlasoval = cursor.fetchone()

    xu = True
    x = True
    if uz_hlasoval[0] == 1:
        sql_update2 = "UPDATE posty SET plikes = plikes - 1 WHERE idposty = %s"
    elif uz_hlasoval[0] == -1:
        sql_update2 = "UPDATE posty SET plikes = plikes + 1 WHERE idposty = %s"
    else:
        x = False

    if akcia == "up" and uz_hlasoval[0] == -1:
        sql_update = "UPDATE posty SET plikes = plikes + 1 WHERE idposty = %s"
        hlasoval_update = "Update hlasovania set hlasoval = 1 WHERE posty_idposty = ( select idposty from posty where idposty = %s) and users_username = %s"
    elif akcia == "down" and uz_hlasoval[0] == 1:
        sql_update = "UPDATE posty SET plikes = plikes - 1 WHERE idposty = %s"
        hlasoval_update = "Update hlasovania set hlasoval = -1 WHERE posty_idposty = ( select idposty from posty where idposty = %s) and users_username = %s"
    else:
        if akcia == "up":
            if uz_hlasoval[0] == 1:
                hlasoval_update = "Update hlasovania set hlasoval = 0 WHERE posty_idposty = ( select idposty from posty where idposty = %s) and users_username = %s "
                xu = False
            else:
                sql_update = "UPDATE posty SET plikes = plikes + 1 WHERE idposty = %s"
                hlasoval_update = "Update hlasovania set hlasoval = 1 WHERE posty_idposty = ( select idposty from posty where idposty = %s) and users_username = %s "
        elif akcia == "down":
            if uz_hlasoval[0] == -1:
                hlasoval_update = "Update hlasovania set hlasoval = 0 WHERE posty_idposty = ( select idposty from posty where idposty = %s) and users_username = %s "
                xu = False
            else:
                sql_update = "UPDATE posty SET plikes = plikes - 1 WHERE idposty = %s"
                hlasoval_update = "Update hlasovania set hlasoval = -1 WHERE posty_idposty = ( select idposty from posty where idposty = %s) and users_username = %s"
        else:
            cursor.close()
            return redirect(url_for('forum'))

    sql_insert = "INSERT INTO hlasovania (posty_idposty, users_username) VALUES (%s, %s)"

    if x:
        cursor.execute(sql_update2, (idposty,))
    if xu:
        cursor.execute(sql_update, (idposty,))
    cursor.execute(hlasoval_update, (idposty, aktualny_pouzivatel))
    cursor.execute(sql_insert, (idposty, aktualny_pouzivatel))
    get_db().commit()
    cursor.close()

    return redirect(url_for('forum'))


@app.route('/vymaz_komentar/<int:idkomenty>', methods=["POST"])
def vymaz_komentar(idkomenty):
    # Overíme, či je používateľ vôbec prihlásený
    if "username" not in session:
        flash("Na vymazanie komentára sa musíš prihlásiť.", "error")
        return redirect(url_for('forum'))

    aktualny_pouzivatel = session["username"]

    cursor = get_db().cursor(buffered=True)
    # Zistíme, kto je autorom tohto konkrétneho komentára
    cursor.execute("SELECT users_username FROM komenty WHERE idkomenty = %s", (idkomenty,))
    koment = cursor.fetchone()

    if koment and (koment[0] == aktualny_pouzivatel or get_current_user_typ() == "admin" or aktualny_pouzivatel == "admin"):
        cursor.execute("DELETE FROM komenty WHERE idkomenty = %s", (idkomenty,))
        get_db().commit()
        flash("Komentár bol úspešne vymazaný.", "success")
    else:
        # Ak sa niekto snaží vymazať cudzí komentár
        flash("Tento komentár nemôžeš vymazať, pretože nie si jeho autorom.", "error")

    cursor.close()
    return redirect(url_for('forum'))

# API T.T
KATALOG_CACHE = None


@app.route('/kartygal')
def kartygal():
    return render_template("kartygal.html")


@app.route('/api/karty')
def api_karty():
    global KATALOG_CACHE
    query = request.args.get('q', '').strip().lower()

    try:
        if KATALOG_CACHE is None:
            url = "https://openrift.app/api/v1/catalog?langs=EN"
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Riftout-MaturitnaPraca/1.0 (student-project)",
                    "Accept": "application/json"
                }
            )
            ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=20, context=ctx) as response:
                raw_data = json.loads(response.read().decode('utf-8'))

            all_cards = []
            all_printings = []

            def scan_catalog(node):
                if isinstance(node, dict):
                    # Objekt je printing (tlač), ak má imageId
                    img_id = node.get("imageId") if node.get("imageId") is not None else node.get("image_id")
                    if img_id is not None and str(img_id) != "":
                        all_printings.append(node)
                    # Objekt je karta, ak má 'name' a typické atribúty karty
                    elif "name" in node and any(k in node for k in ("domains", "energy", "printedRulesText", "tags", "slug", "type", "cardType")):
                        all_cards.append(node)

                    for val in node.values():
                        scan_catalog(val)
                elif isinstance(node, list):
                    for item in node:
                        scan_catalog(item)

            scan_catalog(raw_data)

            # 2. Priradíme ku každému ID karty iba JEDEN obrázok (uprednostníme základnú ne-promo verziu)
            printing_by_card_key = {}
            for p in all_printings:
                img_id = str(p.get("imageId") or p.get("image_id"))
                # Skontrolujeme, či nejde o promo (ak má printing príznak promo)
                is_promo = "promo" in str(p.get("setId", "")).lower() or "promo" in str(p.get("publicCode", "")).lower() or bool(p.get("isPromo"))

                for key in ("cardId", "card_id", "cardSlug", "card_slug", "id", "slug", "name"):
                    val = p.get(key)
                    if val is not None and str(val) != "":
                        k_str = str(val).lower()
                        # Uložíme prvú verziu, alebo prepíšeme promo verziu bežnou verziou
                        if k_str not in printing_by_card_key or (printing_by_card_key[k_str]["is_promo"] and not is_promo):
                            printing_by_card_key[k_str] = {
                                "imageId": img_id,
                                "publicCode": str(p.get("publicCode") or ""),
                                "is_promo": is_promo
                            }

            unique_cards = []
            seen_card_names = set()

            # 3. Prejdeme unikátne karty a ku každej priradíme práve 1 obrázok
            for c in all_cards:
                name = str(c.get("name") or "").strip()
                if not name:
                    continue

                # Kľúč pre unikátnosť karty (podľa mena karty, aby sa každá karta zobrazila len raz)
                name_key = name.lower()
                if name_key in seen_card_names:
                    continue

                matched_print = None
                # Skúsime spárovať cez vnorený zoznam printings na karte, ak existuje
                if isinstance(c.get("printings"), list) and len(c["printings"]) > 0:
                    for cp in c["printings"]:
                        if isinstance(cp, dict) and (cp.get("imageId") or cp.get("image_id")):
                            matched_print = {
                                "imageId": str(cp.get("imageId") or cp.get("image_id")),
                                "publicCode": str(cp.get("publicCode") or c.get("publicCode") or "")
                            }
                            break

                # Ak karta nemá vnorený printing, spárujeme ju cez jej ID/slug/meno
                if not matched_print:
                    for key in ("id", "cardId", "slug", "name", "publicCode"):
                        val = c.get(key)
                        if val is not None and str(val).lower() in printing_by_card_key:
                            matched_print = printing_by_card_key[str(val).lower()]
                            break

                # Ak má samotný objekt karty imageId
                if not matched_print and (c.get("imageId") or c.get("image_id")):
                    matched_print = {
                        "imageId": str(c.get("imageId") or c.get("image_id")),
                        "publicCode": str(c.get("publicCode") or "")
                    }

                if not matched_print:
                    continue

                seen_card_names.add(name_key)
                img_id = matched_print["imageId"]
                code = matched_print["publicCode"] or str(c.get("publicCode") or "")
                domains = " ".join(c.get("domains", [])) if isinstance(c.get("domains"), list) else str(c.get("domains") or "")
                tags = " ".join(c.get("tags", [])) if isinstance(c.get("tags"), list) else str(c.get("tags") or "")
                rules = str(c.get("printedRulesText") or "")

                unique_cards.append({
                    "name": name,
                    "publicCode": code,
                    "searchText": f"{name} {code} {domains} {tags} {rules} {img_id}".lower(),
                    "imageUrl": f"https://openrift.app/media/cards/{img_id}-240w.webp"
                })

            # Fallback: ak sú v JSONe iba printings, odfiltrujeme duplicity podľa cardId / mena
            if len(unique_cards) == 0:
                seen_keys = set()
                for p in all_printings:
                    img_id = str(p.get("imageId") or p.get("image_id"))
                    unique_key = str(p.get("cardId") or p.get("cardSlug") or p.get("name") or img_id).lower()
                    if unique_key in seen_keys:
                        continue
                    seen_keys.add(unique_key)
                    name = str(p.get("name") or p.get("cardSlug") or p.get("publicCode") or img_id)
                    code = str(p.get("publicCode") or "")
                    unique_cards.append({
                        "name": name,
                        "publicCode": code,
                        "searchText": f"{name} {code} {unique_key} {img_id}".lower(),
                        "imageUrl": f"https://openrift.app/media/cards/{img_id}-240w.webp"
                    })

            # Zoradíme karty abecedne podľa názvu
            unique_cards.sort(key=lambda x: x["name"].lower())
            KATALOG_CACHE = unique_cards

        if query:
            filtered = [c for c in KATALOG_CACHE if query in c["searchText"]]
        else:
            filtered = KATALOG_CACHE

        return jsonify({"cards": filtered}), 200

    except Exception as e:
        print("Chyba v /api/karty:", e)
        return jsonify({"error": str(e)}), 500


# --- LOBBY A HRANIE (/play.page) ---

@app.route('/play.page')
def playpage():
    cursor = get_db().cursor(buffered=True)

    # Načítame všetky dostupné decky (spolu s menom legendy z tabuľky legends)
    # Obaja hráči si tak môžu vybrať ktorýkoľvek deck (aj ten istý)
    sql_decks = """
        SELECT d.iddeck, d.users_username, l.meno, l.farba1, l.farba2
        FROM deck d
        LEFT JOIN legends l ON d.legends_idlegends = l.idlegends
        ORDER BY d.iddeck DESC
    """
    cursor.execute(sql_decks)
    decks_data = cursor.fetchall()

    decks = []
    for d in decks_data:
        decks.append({
            'iddeck': d[0],
            'autor': d[1],
            'legenda': d[2] if d[2] else f"Deck #{d[0]}",
            'farba1': d[3] or "",
            'farba2': d[4] or ""
        })

    # Načítame všetky aktívne lobby (čakajúce aj prebiehajúce)
    sql_lobbies = """
        SELECT l.idlobby, l.player1_username, l.player1_iddeck,
               l.player2_username, l.player2_iddeck, l.stav, l.vytvorenie,
               leg1.meno AS p1_legenda, leg2.meno AS p2_legenda
        FROM lobby l
        LEFT JOIN deck d1 ON l.player1_iddeck = d1.iddeck
        LEFT JOIN legends leg1 ON d1.legends_idlegends = leg1.idlegends
        LEFT JOIN deck d2 ON l.player2_iddeck = d2.iddeck
        LEFT JOIN legends leg2 ON d2.legends_idlegends = leg2.idlegends
        ORDER BY l.vytvorenie DESC
    """
    cursor.execute(sql_lobbies)
    lobbies_data = cursor.fetchall()
    cursor.close()

    lobbies = []
    for row in lobbies_data:
        lobbies.append({
            'idlobby': row[0],
            'player1': row[1],
            'player1_iddeck': row[2],
            'player2': row[3],
            'player2_iddeck': row[4],
            'stav': row[5],
            'vytvorenie': row[6],
            'p1_legenda': row[7] if row[7] else f"Deck #{row[2]}",
            'p2_legenda': row[8] if row[8] else (f"Deck #{row[4]}" if row[4] else None)
        })

    return render_template("playpage.html", decks=decks, lobbies=lobbies)


@app.route('/create_lobby', methods=["POST"])
def create_lobby():
    if "username" not in session:
        flash("Pre vytvorenie lobby sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    iddeck = request.form.get("iddeck")
    if not iddeck:
        flash("Musíš si vybrať deck!", "error")
        return redirect(url_for('playpage'))

    aktualny_cas = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    sql = """
        INSERT INTO lobby (player1_username, player1_iddeck, stav, vytvorenie)
        VALUES (%s, %s, 'waiting', %s)
    """
    cursor = get_db().cursor(buffered=True)
    cursor.execute(sql, (session["username"], iddeck, aktualny_cas))
    get_db().commit()
    cursor.close()

    flash("Lobby bolo úspešne vytvorené! Čaká sa na druhého hráča.", "success")
    return redirect(url_for('playpage'))


@app.route('/join_lobby/<int:idlobby>', methods=["POST"])
def join_lobby(idlobby):
    if "username" not in session:
        flash("Pre pripojenie do lobby sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    iddeck = request.form.get("iddeck")
    if not iddeck:
        flash("Musíš si vybrať deck!", "error")
        return redirect(url_for('playpage'))

    aktualny_hrac = session["username"]

    cursor = get_db().cursor(buffered=True)
    cursor.execute("SELECT player1_username, player2_username FROM lobby WHERE idlobby = %s", (idlobby,))
    lobby_row = cursor.fetchone()

    if not lobby_row:
        cursor.close()
        flash("Lobby neexistuje.", "error")
        return redirect(url_for('playpage'))

    if lobby_row[0] == aktualny_hrac:
        cursor.close()
        flash("Nemôžeš sa pripojiť do vlastného lobby ako druhý hráč!", "error")
        return redirect(url_for('playpage'))

    if lobby_row[1] is not None:
        cursor.close()
        flash("Toto lobby je už plné.", "error")
        return redirect(url_for('playpage'))

    sql = """
        UPDATE lobby
        SET player2_username = %s, player2_iddeck = %s, stav = 'playing'
        WHERE idlobby = %s
    """
    cursor.execute(sql, (aktualny_hrac, iddeck, idlobby))
    get_db().commit()
    cursor.close()

    flash("Úspešne si sa pripojila do lobby! Hra začína.", "success")
    return redirect(url_for('playpage'))


@app.route('/delete_lobby/<int:idlobby>', methods=["POST"])
def delete_lobby(idlobby):
    if "username" not in session:
        return redirect(url_for('login'))

    aktualny_hrac = session["username"]
    cursor = get_db().cursor(buffered=True)
    cursor.execute("SELECT player1_username, player2_username FROM lobby WHERE idlobby = %s", (idlobby,))
    lobby_row = cursor.fetchone()

    if lobby_row and (aktualny_hrac in (lobby_row[0], lobby_row[1]) or get_current_user_typ() == "admin" or aktualny_hrac == "admin"):
        cursor.execute("DELETE FROM lobby WHERE idlobby = %s", (idlobby,))
        get_db().commit()
        flash("Lobby bolo ukončené a vymazané.", "success")

    cursor.close()
    return redirect(url_for('playpage'))

#Najväčšie peklo aka decky T.T

# Pomocná funkcia na výpočet "how long ago" z vytvorenie DATETIME

def time_ago(dt):
    if not dt:
        return "nedávno"
    if isinstance(dt, str):
        try:
            dt = datetime.strptime(dt, '%Y-%m-%d %H:%M:%S')
        except ValueError:
            return dt
    diff = datetime.now() - dt
    seconds = int(diff.total_seconds())
    if seconds < 60:
        return "práve teraz"
    elif seconds < 3600:
        return f"pred {seconds // 60} min."
    elif seconds < 86400:
        return f"pred {seconds // 3600} hod."
    else:
        return f"pred {seconds // 86400} dňami"

def blob_to_base64(blob_data):
    if blob_data:
        return base64.b64encode(blob_data).decode("utf-8")
    return None    

@app.route('/admin/legends', methods=["GET", "POST"])
def admin_legends():
    if get_current_user_typ() not in ("admin", "editor") and session.get("username") != "admin":
        flash("Prístup zamietnutý! Legendy môže pridávať iba admin alebo editor.", "error")
        return redirect(url_for('decky'))

    cursor = get_db().cursor(buffered=True)

    if request.method == "POST":
        meno = request.form.get("meno", "").strip()
        set_code = request.form.get("set", "").strip().upper()[:3]
        farba1 = request.form.get("farba1", "").strip()
        farba2 = request.form.get("farba2", "").strip()
        file = request.files.get("obrazok")

        if not meno or not file or file.filename == '':
            flash("Musíš zadať meno legendy a vybrať obrázok!", "error")
        else:
            obrazok_blob = file.read()
            sql_insert = """
                INSERT INTO legends (meno, `set`, farba1, farba2, obrazok)
                VALUES (%s, %s, %s, %s, %s)
            """
            cursor.execute(sql_insert, (meno, set_code, farba1, farba2, obrazok_blob))
            get_db().commit()
            flash(f"Legenda '{meno}' bola úspešne uložená do databázy!", "success")
            cursor.close()
            return redirect(url_for('admin_legends'))

    cursor.execute("SELECT idlegends, meno, `set`, farba1, farba2, obrazok FROM legends ORDER BY idlegends DESC")
    rows = cursor.fetchall()
    cursor.close()

    legends_list = []
    for r in rows:
        legends_list.append({
            'idlegends': r[0],
            'meno': r[1],
            'set': r[2] or '',
            'farba1': r[3] or '',
            'farba2': r[4] or '',
            'obrazok_b64': blob_to_base64(r[5])
        })

    return render_template("adminlegends.html", legends=legends_list)

@app.route('/admin/legends/delete/<int:idlegends>', methods=["POST"])
def delete_legend(idlegends):
    if get_current_user_typ() not in ("admin", "editor") and session.get("username") != "admin":
        flash("Nemáš oprávnenie vymazať legendu.", "error")
        return redirect(url_for('decky'))

    cursor = get_db().cursor(buffered=True)
    cursor.execute("DELETE FROM legends WHERE idlegends = %s", (idlegends,))
    get_db().commit()
    cursor.close()

    flash("Legenda bola vymazaná.", "success")
    return redirect(url_for('admin_legends'))

@app.route('/admin/karty', methods=["GET", "POST"])
def admin_karty():
    if get_current_user_typ() not in ("admin", "editor") and session.get("username") != "admin":
        flash("Prístup zamietnutý! Karty môže pridávať iba admin alebo editor.", "error")
        return redirect(url_for('decky'))

    cursor = get_db().cursor(buffered=True)

    if request.method == "POST":
        nazovkarty = request.form.get("nazovkarty", "").strip()
        set_code = request.form.get("set", "").strip().upper()[:3]
        farba1 = request.form.get("farba1", "").strip()
        farba2 = request.form.get("farba2", "").strip()
        file = request.files.get("obrazok")

        if not nazovkarty or not file or file.filename == '':
            flash("Musíš zadať názov karty a vybrať obrázok!", "error")
        else:
            obrazok_blob = file.read()
            sql_insert = """
                INSERT INTO karty (nazovkarty, `set`, obrazok, farba1, farba2)
                VALUES (%s, %s, %s, %s, %s)
            """
            cursor.execute(sql_insert, (nazovkarty, set_code, obrazok_blob, farba1, farba2))
            get_db().commit()
            flash(f"Karta '{nazovkarty}' bola úspešne uložená do databázy!", "success")
            cursor.close()
            return redirect(url_for('admin_karty'))

    cursor.execute("SELECT idkarty, nazovkarty, `set`, obrazok, farba1, farba2 FROM karty ORDER BY idkarty DESC")
    rows = cursor.fetchall()
    cursor.close()

    karty_list = []
    for r in rows:
        karty_list.append({
            'idkarty': r[0],
            'nazovkarty': r[1],
            'set': r[2] or '',
            'obrazok_b64': blob_to_base64(r[3]),
            'farba1': r[4] or '',
            'farba2': r[5] or ''
        })

    return render_template("addkarty.html", karty=karty_list)

@app.route('/admin/karty/delete/<int:idkarty>', methods=["POST"])
def delete_karta(idkarty):
    if get_current_user_typ() not in ("admin", "editor") and session.get("username") != "admin":
        flash("Nemáš oprávnenie vymazať kartu.", "error")
        return redirect(url_for('decky'))

    cursor = get_db().cursor(buffered=True)
    cursor.execute("DELETE FROM deck_has_karty WHERE karty_idkarty = %s", (idkarty,))
    cursor.execute("DELETE FROM karty WHERE idkarty = %s", (idkarty,))
    get_db().commit()
    cursor.close()

    flash("Karta bola vymazaná.", "success")
    return redirect(url_for('admin_karty'))

@app.route('/decky')
def decky():
    selected_legend = request.args.get('legend', type=int)
    sort_by = request.args.get('sort', 'newest')
    current_user = session.get("username")

    cursor = get_db().cursor(buffered=True)

    # 1. Načítame všetky legendy
    cursor.execute("SELECT idlegends, meno, `set`, farba1, farba2, obrazok FROM legends ORDER BY meno ASC")
    legends_rows = cursor.fetchall()
    legends = []
    for r in legends_rows:
        legends.append({
            'idlegends': r[0],
            'meno': r[1],
            'set': r[2] or '',
            'farba1': r[3] or '',
            'farba2': r[4] or '',
            'obrazok_b64': blob_to_base64(r[5])
        })

    # 2. Načítame decky (upravené pre tabuľku deck_has_karty!)
    sql = sql = """
        SELECT d.iddeck, d.nazov, d.vytvorenie, d.users_username, d.dlikes, d.legends_idlegends,
               l.meno AS legenda_meno, l.farba1, l.farba2, l.obrazok,
               u.picture,
               COALESCE((SELECT COUNT(*) FROM deck_has_karty dhk WHERE dhk.deck_iddeck = d.iddeck), 0) AS pocet_kariet
        FROM deck d
        LEFT JOIN legends l ON d.legends_idlegends = l.idlegends
        LEFT JOIN users u ON d.users_username = u.username
    """
    params = []
    if selected_legend:
        sql += " WHERE d.legends_idlegends = %s"
        params.append(selected_legend)

    if sort_by == 'top':
        sql += " ORDER BY d.dlikes DESC, d.vytvorenie DESC"
    else:
        sql += " ORDER BY d.vytvorenie DESC, d.iddeck DESC"

    cursor.execute(sql, tuple(params))
    rows = cursor.fetchall()

    # 3. Načítame hlasy prihláseného používateľa
    user_votes = {}
    if current_user:
        cursor.execute(
            "SELECT deck_iddeck, hlasoval FROM hlasovania_za_deck WHERE users_username = %s",
            (current_user,)
        )
        for v_row in cursor.fetchall():
            user_votes[v_row[0]] = v_row[1]

    cursor.close()

    decks_list = []
    for r in rows:
        decks_list.append({
            'iddeck': r[0],
            'nazov': r[1] if r[1] else f"Deck #{r[0]}",
            'kedy': time_ago(r[2]),
            'autor': r[3],
            'dlikes': r[4] if r[4] is not None else 0,
            'idlegends': r[5],
            'legenda_meno': r[6] or "Neznáma legenda",
            'farba1': r[7] or "",
            'farba2': r[8] or "",
            'legend_b64': blob_to_base64(r[9]),
            'autor_pic': blob_to_base64(r[10]),
            'pocet_kariet': int(r[11] or 0),
            'user_vote': user_votes.get(r[0], 0)
        })

    return render_template(
        "decky.html",
        decks=decks_list,
        legends=legends,
        selected_legend=selected_legend,
        sort_by=sort_by
    )

@app.route('/vytvor_deck', methods=["POST"])
def vytvor_deck():
    if "username" not in session:
        flash("Pre vytvorenie decku sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    nazov = request.form.get("nazov", "").strip()
    idlegends = request.form.get("idlegends", type=int)

    if not nazov or not idlegends:
        flash("Zadaj názov decku a vyber legendu!", "error")
        return redirect(url_for('decky'))

    aktualny_cas = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    cursor = get_db().cursor(buffered=True)
    sql = """
        INSERT INTO deck (legends_idlegends, users_username, vytvorenie, poslednazmena, nazov, dlikes)
        VALUES (%s, %s, %s, %s, %s, 0)
    """
    cursor.execute(sql, (idlegends, session["username"], aktualny_cas, aktualny_cas, nazov))
    get_db().commit()
    new_id = cursor.lastrowid
    cursor.close()

    flash("Deck bol vytvorený! Teraz doň môžeš pridať karty.", "success")
    return redirect(url_for('deck_detail', iddeck=new_id))

@app.route('/hlasuj_deck/<int:iddeck>/<akcia>', methods=["POST"])
def hlasuj_deck(iddeck, akcia):
    if "username" not in session:
        flash("Pre hlasovanie za deck sa musíš prihlásiť.", "error")
        return redirect(url_for('decky'))

    aktualny_pouzivatel = session["username"]
    cursor = get_db().cursor(buffered=True)

    cursor.execute("SELECT users_username FROM deck WHERE iddeck = %s", (iddeck,))
    deck_row = cursor.fetchone()

    if not deck_row:
        cursor.close()
        return redirect(url_for('decky'))

    if deck_row[0] == aktualny_pouzivatel:
        cursor.close()
        flash("Nemôžeš hlasovať za svoj vlastný deck!", "error")
        return redirect(request.referrer or url_for('decky'))

    cursor.execute(
        "SELECT hlasoval FROM hlasovania_za_deck WHERE deck_iddeck = %s AND users_username = %s",
        (iddeck, aktualny_pouzivatel)
    )
    uz_hlasoval = cursor.fetchone()

    if not uz_hlasoval:
        cursor.execute(
            "INSERT INTO hlasovania_za_deck (deck_iddeck, users_username, hlasoval) VALUES (%s, %s, 0)",
            (iddeck, aktualny_pouzivatel)
        )
        get_db().commit()
        stary_hlas = 0
    else:
        stary_hlas = uz_hlasoval[0]

    if akcia == "up":
        novy_hlas = 0 if stary_hlas == 1 else 1
    elif akcia == "down":
        novy_hlas = 0 if stary_hlas == -1 else -1
    else:
        cursor.close()
        return redirect(request.referrer or url_for('decky'))

    rozdiel = novy_hlas - stary_hlas

    cursor.execute("UPDATE deck SET dlikes = dlikes + %s WHERE iddeck = %s", (rozdiel, iddeck))
    cursor.execute(
        "UPDATE hlasovania_za_deck SET hlasoval = %s WHERE deck_iddeck = %s AND users_username = %s",
        (novy_hlas, iddeck, aktualny_pouzivatel)
    )
    get_db().commit()
    cursor.close()

    return redirect(request.referrer or url_for('decky'))


@app.route('/deck/<int:iddeck>')
def deck_detail(iddeck):
    cursor = get_db().cursor(buffered=True)
    sql = """
        SELECT d.iddeck, d.nazov, d.vytvorenie, d.users_username, d.dlikes,
               l.meno, l.farba1, l.farba2, l.obrazok, u.picture
        FROM deck d
        LEFT JOIN legends l ON d.legends_idlegends = l.idlegends
        LEFT JOIN users u ON d.users_username = u.username
        WHERE d.iddeck = %s
    """
    cursor.execute(sql, (iddeck,))
    row = cursor.fetchone()

    if not row:
        cursor.close()
        flash("Tento deck neexistuje.", "error")
        return redirect(url_for('decky'))

    deck_info = {
        'iddeck': row[0],
        'nazov': row[1] or f"Deck #{row[0]}",
        'kedy': time_ago(row[2]),
        'autor': row[3],
        'dlikes': row[4] if row[4] is not None else 0,
        'legenda_meno': row[5] or "Neznáma legenda",
        'farba1': row[6] or "",
        'farba2': row[7] or "",
        'legend_b64': blob_to_base64(row[8]),
        'autor_pic': blob_to_base64(row[9])
    }

    # Načítame karty, ktoré už sú pridané v tomto decku (cez deck_has_karty + karty)
    cursor.execute("""
        SELECT k.idkarty, k.nazovkarty, k.`set`, k.obrazok, k.farba1, k.farba2, COUNT(*) AS pocet
        FROM deck_has_karty dhk
        JOIN karty k ON dhk.karty_idkarty = k.idkarty
        WHERE dhk.deck_iddeck = %s
        GROUP BY k.idkarty, k.nazovkarty, k.`set`, k.obrazok, k.farba1, k.farba2
        ORDER BY k.nazovkarty ASC
    """, (iddeck,))
    cards_rows = cursor.fetchall()

    deck_cards = []
    total_cards = 0
    for c in cards_rows:
        deck_cards.append({
            'idkarty': c[0],
            'name': c[1],
            'set': c[2] or '',
            'obrazok_b64': blob_to_base64(c[3]),
            'farba1': c[4] or '',
            'farba2': c[5] or '',
            'pocet': c[6]
        })
        total_cards += c[6]

    # Načítame všetky dostupné hrateľné karty z tabuľky karty pre výber do decku
    cursor.execute("SELECT idkarty, nazovkarty, `set`, obrazok, farba1, farba2 FROM karty ORDER BY nazovkarty ASC")
    all_karty_rows = cursor.fetchall()
    cursor.close()

    available_cards = []
    for k in all_karty_rows:
        available_cards.append({
            'idkarty': k[0],
            'nazovkarty': k[1],
            'set': k[2] or '',
            'obrazok_b64': blob_to_base64(k[3]),
            'farba1': k[4] or '',
            'farba2': k[5] or ''
        })

    is_owner = ("username" in session) and (
        session["username"] == deck_info["autor"] or get_current_user_typ() == "admin" or session["username"] == "admin"
    )
    return render_template(
        "deck_builder.html",
        deck=deck_info,
        deck_cards=deck_cards,
        available_cards=available_cards,
        total_cards=total_cards,
        is_owner=is_owner
    )


@app.route('/deck/<int:iddeck>/add_card/<int:idkarty>', methods=["POST"])
def add_card_to_deck(iddeck, idkarty):
    if "username" not in session:
        return redirect(url_for('login'))

    cursor = get_db().cursor(buffered=True)
    cursor.execute("SELECT users_username FROM deck WHERE iddeck = %s", (iddeck,))
    d_row = cursor.fetchone()

    if not d_row or (d_row[0] != session["username"] and get_current_user_typ() != "admin" and session["username"] != "admin"):
        cursor.close()
        flash("Nemáš oprávnenie upravovať tento deck.", "error")
        return redirect(url_for('deck_detail', iddeck=iddeck))

    cursor.execute(
        "SELECT COUNT(*) FROM deck_has_karty WHERE deck_iddeck = %s AND karty_idkarty = %s",
        (iddeck, idkarty)
    )
    existing_count = cursor.fetchone()[0]

    if existing_count >= 1:
        flash("Táto karta už v decku je!", "error")
    else:
        cursor.execute(
            "INSERT INTO deck_has_karty (deck_iddeck, karty_idkarty) VALUES (%s, %s)",
            (iddeck, idkarty)
        )
        aktualny_cas = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        cursor.execute("UPDATE deck SET poslednazmena = %s WHERE iddeck = %s", (aktualny_cas, iddeck))
        get_db().commit()

    cursor.close()
    return redirect(url_for('deck_detail', iddeck=iddeck))


@app.route('/deck/<int:iddeck>/remove_card/<int:idkarty>', methods=["POST"])
def remove_card_from_deck(iddeck, idkarty):
    if "username" not in session:
        return redirect(url_for('login'))

    cursor = get_db().cursor(buffered=True)
    cursor.execute("SELECT users_username FROM deck WHERE iddeck = %s", (iddeck,))
    d_row = cursor.fetchone()

    if d_row and (d_row[0] == session["username"] or get_current_user_typ() == "admin" or session["username"] == "admin"):
        cursor.execute(
            "DELETE FROM deck_has_karty WHERE deck_iddeck = %s AND karty_idkarty = %s",
            (iddeck, idkarty)
        )
        aktualny_cas = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        cursor.execute("UPDATE deck SET poslednazmena = %s WHERE iddeck = %s", (aktualny_cas, iddeck))
        get_db().commit()

    cursor.close()
    return redirect(url_for('deck_detail', iddeck=iddeck))


@app.route('/vymaz_deck/<int:iddeck>', methods=["POST"])
def vymaz_deck(iddeck):
    if "username" not in session:
        return redirect(url_for('login'))

    cursor = get_db().cursor(buffered=True)
    cursor.execute("SELECT users_username FROM deck WHERE iddeck = %s", (iddeck,))
    d_row = cursor.fetchone()

    if d_row and (d_row[0] == session["username"] or get_current_user_typ() == "admin" or session["username"] == "admin"):
        cursor.execute("DELETE FROM hlasovania_za_deck WHERE deck_iddeck = %s", (iddeck,))
        cursor.execute("DELETE FROM deck_has_karty WHERE deck_iddeck = %s", (iddeck,))
        cursor.execute("DELETE FROM lobby WHERE player1_iddeck = %s OR player2_iddeck = %s", (iddeck, iddeck))
        cursor.execute("DELETE FROM deck WHERE iddeck = %s", (iddeck,))
        get_db().commit()
        flash("Deck bol vymazaný.", "success")

    cursor.close()
    return redirect(url_for('decky'))

#Panely pre admina
@app.route('/admin_panel')
def admin_panel():
    if "username" not in session:
        flash("Pre prístup sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    if get_current_user_typ() != "admin":
        flash("Prístup zamietnutý! Táto stránka je iba pre administrátorov.", "error")
        return redirect(url_for('homepage'))

    return render_template("admin_panel.html")

#Panely pre editora 
@app.route('/editor_panel')
def editor_panel():
    if "username" not in session:
        flash("Pre prístup sa musíš prihlásiť.", "error")
        return redirect(url_for('login'))

    if get_current_user_typ() not in ("editor", "admin"):
        flash("Prístup zamietnutý! Táto stránka je iba pre editorov.", "error")
        return redirect(url_for('homepage'))

    return render_template("editor_panel.html")

#Pomocné funkcie 
def get_current_user_typ():
    if "username" not in session:
        return None
    cursor = get_db().cursor(buffered=True)
    cursor.execute("SELECT typ FROM users WHERE username=%s", (session["username"],))
    row = cursor.fetchone()
    cursor.close()
    return str(row[0]).strip().lower() if row and row[0] else None

# --- SPUSTENIE SERVERA (MUSÍ BYŤ ÚPLNE NA KONCI) ---
if __name__ == "__main__":
    app.run(debug=True)