import time
"""Hace capturas de pantalla del programa en GitHub Actions (Windows) para revisar el diseño sin abrirlo.
Crea una pequeña biblioteca de prueba (tonos de 4 s con etiquetas y portadas) y guarda PNG en la carpeta «shots»."""
import os, sys, json, time, tempfile, subprocess, shutil, faulthandler
faulthandler.dump_traceback_later(480, exit=True)   # si algo se cuelga, muestra dónde
sys.path.insert(0, os.path.join(os.getcwd(), "src"))
from PyQt6.QtCore import QSettings, QTimer, Qt, QByteArray, QBuffer, QIODevice, QRectF
from PyQt6.QtGui import QImage, QColor, QPainter, QLinearGradient, QFont
from PyQt6.QtWidgets import QApplication, QWidget

OUT = os.path.abspath("shots")
os.makedirs(OUT, exist_ok=True)
app = QApplication(sys.argv)
app.setApplicationName("Music Manager")
import music_manager as mm, i18n, icons
i18n.install_hooks()
_deco = icons.IconDeco(app)
app.installEventFilter(_deco)
_polish = mm.DialogPolish()
app.installEventFilter(_polish)


_n = [0]
import traceback
def _exc(t, v, tb):
    print("EXC:", ascii("".join(traceback.format_exception(t, v, tb))), flush=True)
sys.excepthook = _exc


def close_unexpected():
    """Cualquier ventana modal inesperada (avisos, preguntas) se captura y se cierra para no colgarse."""
    try:
        m = QApplication.activeModalWidget()
        if m is not None and not getattr(m, "_expected", False):
            _n[0] += 1
            m.grab().save(os.path.join(OUT, f"inesperado_{_n[0]}.png"))
            m.close()
            print("modal inesperado:", type(m).__name__, ascii(m.windowTitle()), flush=True)
    except Exception as e:
        print("guardia:", e, flush=True)


_guard = QTimer()
_guard.timeout.connect(close_unexpected)
_guard.start(2500)


def wait(ms):
    t = time.time() + ms / 1000
    while time.time() < t:
        app.processEvents()
        time.sleep(0.01)


def shot(widget, name):
    wait(300)
    widget.grab().save(os.path.join(OUT, name + ".png"))
    print("captura", ascii(name), flush=True)


def cover(c1, c2, text):
    im = QImage(600, 600, QImage.Format.Format_RGB32)
    p = QPainter(im)
    g = QLinearGradient(0, 0, 600, 600)
    g.setColorAt(0, QColor(c1))
    g.setColorAt(1, QColor(c2))
    p.fillRect(im.rect(), g)
    f = QFont("Segoe UI", 54)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QRectF(30, 30, 540, 540), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
    p.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    im.save(buf, "JPG", 90)
    return bytes(ba)


# ---------------------------------------------------------------- biblioteca de prueba
root = os.path.join(tempfile.gettempdir(), "Musica de prueba")
shutil.rmtree(root, ignore_errors=True)
import imageio_ffmpeg
from mutagen.easyid3 import EasyID3
from mutagen.id3 import ID3, APIC
ff = imageio_ffmpeg.get_ffmpeg_exe()
albums = [("Aurora Norte", "Luces de Ciudad", "2021", "Synthpop", "#ff5f6d", "#ffc371",
           ["Neón en la lluvia", "Medianoche", "Avenida Central", "Señales", "Último tren"]),
          ("Los Andes Trío", "Raíces", "2019", "Folk andino", "#11998e", "#38ef7d",
           ["Viento de altura", "Quebrada", "Cholita linda"]),
          ("DJ Kora", "Pulse", "2023", "House", "#7f00ff", "#e100ff", ["Pulse", "Deep Blue", "Sunrise (Extended Mix)"])]
first = None
for artist, album, year, genre, c1, c2, songs in albums:
    d = os.path.join(root, genre, artist)
    os.makedirs(d, exist_ok=True)
    art = cover(c1, c2, album)
    for i, title in enumerate(songs, 1):
        p = os.path.join(d, f"{i:02d}. {artist} - {title}.mp3")
        subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency={300 + 60 * i}:duration=4",
                        "-q:a", "5", "-y", p], check=True)
        t = EasyID3()
        t.update({"title": title, "artist": artist, "album": album, "albumartist": artist, "date": year,
                  "genre": genre, "tracknumber": str(i)})
        t.save(p)
        id3 = ID3(p)
        id3.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=art))
        id3.save(p)
    first = first or d

cfg = QSettings("MusicManager", "MusicManager")
cfg.clear()
for k, v in {"welcomed": 1, "auto_update": 0, "last_dir": first, "open_last": 1, "pinned": json.dumps([root]),
             "theme": "dark", "last_version": mm.APP_VERSION}.items():
    cfg.setValue(k, v)
cfg.sync()

_fit = mm.FitDialogs(app)
app.installEventFilter(_fit)
w = mm.Main()
w.resize(1366, 768)
w.show()
wait(3500)
try:
    w.tree.reveal(first)
except Exception:
    pass
w.list.setCurrentRow(1)
wait(1500)
shot(w, "01_principal_oscuro")
w.set_view_mode("details")
wait(800)
shot(w, "02_detalles")
w.set_view_mode("list")
wait(800)
shot(w, "03_lista")
w.set_view_mode("icons")
w.show_right_tab(1)
wait(500)
shot(w, "04_letra")
w.show_right_tab(0)


def grab_modal(name):
    def go():
        m = QApplication.activeModalWidget()
        if m is not None:
            m.grab().save(os.path.join(OUT, name + ".png"))
            print("captura", ascii(name), flush=True)
            m.reject()
    QTimer.singleShot(1500, go)


grab_modal("05_ajustes")
w.open_settings("general")

paths = [w.list.item(r).data(mm.PATH_ROLE) for r in range(w.list.count()) if w.list.item(r).data(mm.KIND_ROLE) != "dir"]
import picard_tools
for name, dlg in (("06_acoustid", picard_tools.AcoustIdDialog(w, paths)),
                  ("07_emparejar_album", picard_tools.AlbumMatchDialog(w, paths, mm.tech_info))):
    i18n.retranslate(dlg)
    dlg.show()
    shot(dlg, name)
    dlg.close()
import navidrome
dlg = navidrome.NavidromeDialog(w, first, mm.AUDIO_EXT, mm.read_tags, mm.inspect_file, mm.find_folder_image)
dlg.show()
shot(dlg, "08_navidrome")
dlg.close()
import folders_by
dlg = folders_by.FoldersByDialog(w, paths, mm.tech_info)
dlg.show()
shot(dlg, "09_crear_carpetas")
dlg.close()

# ---------------- «Separar carpeta por artista»
try:
    import imageio_ffmpeg, subprocess as _sp
    _ff = imageio_ffmpeg.get_ffmpeg_exe()
    mez = os.path.join(root, "Mezcla")
    os.makedirs(mez, exist_ok=True)
    for name, art in (("01. Uno.mp3", "Bunbury"), ("02. Dos.mp3", "BUNBURY"), ("03. Tres.mp3", "Café Tacvba feat. X"),
                      ("04. Cuatro.mp3", "Café Tacvba"), ("05. Tungas - Dicen Que Estoy Muerto.mp3", "")):
        cmd = [_ff, "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", "-c:a", "libmp3lame", "-b:a", "64k"]
        if art:
            cmd += ["-metadata", "artist=" + art]
        _sp.run(cmd + ["-y", os.path.join(mez, name)], check=True)
    os.makedirs(os.path.join(mez, "bunbury"), exist_ok=True)   # ya existía en minúsculas: se reutiliza
    w.load_folder(mez)
    wait(600)
    w.open_split_artist(mez)
    wait(800)
    dlg = w._tool
    shot(dlg, "s_separar_artista")
    plan = [(os.path.basename(a), os.path.relpath(b, mez)) for a, b in dlg.plan]
    print("separar plan:", ascii(plan), flush=True)
    _q = folders_by.QMessageBox.question
    folders_by.QMessageBox.question = staticmethod(lambda *a, **k: folders_by.QMessageBox.StandardButton.Yes)
    dlg.run()
    for _ in range(100):
        if dlg.worker is None:
            break
        wait(100)
    folders_by.QMessageBox.question = _q
    tree_now = sorted(os.path.relpath(os.path.join(d, f), mez) for d, _, fs in os.walk(mez) for f in fs)
    print("separar resultado:", ascii(tree_now), flush=True)
    assert os.path.join("bunbury", "01. Uno.mp3") in tree_now and os.path.join("bunbury", "02. Dos.mp3") in tree_now
    assert os.path.join("Café Tacvba", "03. Tres.mp3") in tree_now
    assert os.path.join("Tungas", "05. Tungas - Dicen Que Estoy Muerto.mp3") in tree_now
    dlg.close()
    w.undo_fs()
    wait(500)
    back = sorted(f for f in os.listdir(mez) if f.endswith(".mp3"))
    print("separar deshacer:", ascii(back), flush=True)
    assert len(back) == 5
except Exception:
    print("FALLO separar", ascii(traceback.format_exc()), flush=True)

# ---------------- interacciones (sombrear en el árbol, renombrar, recuadro de selección, menú Herramientas)
from PyQt6.QtTest import QTest
from PyQt6.QtCore import QPoint
try:
    t = w.tree
    items = [it for it in t.all_items() if it.data(0, mm.PATH_ROLE) and it.parent() is not None and it.parent().parent() is None]
    print("árbol hijos:", [ascii(i.text(0)) for i in items], flush=True)
    if len(items) >= 3:
        r1, r3 = t.visualItemRect(items[0]), t.visualItemRect(items[2])
        vp = t.viewport()
        QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r1.center())
        for k in range(1, 9):
            QTest.mouseMove(vp, QPoint(r1.center().x(), r1.center().y() + (r3.center().y() - r1.center().y()) * k // 8))
            wait(40)
        shot(w, "11_sombrear_arbol")
        QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r3.center())
        print("árbol seleccionadas:", len(t.selectedItems()), flush=True)
        wait(400)
        w.rename_folder(items[1].data(0, mm.PATH_ROLE), t)
        wait(500)
        shot(w, "12_renombrar_carpeta")
        fw = QApplication.focusWidget()
        if fw is not None:
            QTest.keyClick(fw, Qt.Key.Key_Escape)
        wait(300)
except Exception as e:
    print("árbol error:", ascii(str(e)), flush=True)
try:
    w.load_folder(first)
    wait(800)
    w.list.clearSelection()
    w.list.setCurrentRow(1)
    w.list.item(1).setSelected(True)
    wait(400)
    w.rename_selected()
    wait(500)
    shot(w, "13_renombrar_cancion")
    fw = QApplication.focusWidget()
    if fw is not None:
        QTest.keyClick(fw, Qt.Key.Key_Escape)
    wait(300)
    vp = w.list.viewport()
    a, b = QPoint(vp.width() - 10, vp.height() - 10), QPoint(60, 40)
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    for k in range(1, 9):
        QTest.mouseMove(vp, QPoint(a.x() + (b.x() - a.x()) * k // 8, a.y() + (b.y() - a.y()) * k // 8))
        wait(40)
    shot(w, "14_recuadro_lista")
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)
    wait(300)
except Exception as e:
    print("lista error:", ascii(str(e)), flush=True)
try:
    for a in w.menuBar().actions():
        if a.menu() is not None and "Herramientas" in a.text().replace("&", ""):
            mnu = a.menu()
            mnu.popup(w.mapToGlobal(QPoint(300, 30)))
            wait(700)
            mnu.grab().save(os.path.join(OUT, "15_menu_herramientas.png"))
            print("captura menu", flush=True)
            subs = [x.menu() for x in mnu.actions() if x.menu() is not None]
            if subs:
                g = mnu.mapToGlobal(QPoint(mnu.width() - 4, 4))
                subs[1 if len(subs) > 1 else 0].popup(g)
                wait(600)
                subs[1 if len(subs) > 1 else 0].grab().save(os.path.join(OUT, "15b_submenu.png"))
                subs[1 if len(subs) > 1 else 0].close()
            mnu.close()
except Exception as e:
    print("menu error:", ascii(str(e)), flush=True)

try:
    house = os.path.join(root, "House", "DJ Kora")
    hp = [os.path.join(house, f) for f in sorted(os.listdir(house))]
    import music_manager as _mm
    print("parentesis:", [ascii(_mm.Main.strip_parens(t)) for t in
                          ("Bubble \U0001F174", "Album (Deluxe Edition) [Explicit]", "\u24ba Hola (Remix)")], flush=True)
    assert _mm.Main.strip_parens("Bubble \U0001F174") == "Bubble"
    nums = [_mm.Main.strip_numbering(t) for t in ("8. Hola", "8.1 Hola", "08 - Hola", "7 Rings", "9-1-1 Emergency",
                                                  "2-09. Bunbury - Hola", "3-2-1 Go", "03 Grupo Nectar - Hola",
                                                  "09. 3BallMTY, Morenito - Tu Carita", "09. 50 Cent - Hola")]
    print("numeracion:", ascii(nums), flush=True)
    assert nums == ["Hola", "Hola", "Hola", "7 Rings", "9-1-1 Emergency", "Bunbury - Hola", "3-2-1 Go", "Grupo Nectar - Hola",
                    "3BallMTY, Morenito - Tu Carita", "50 Cent - Hola"]
    w.pending.setdefault(hp[0], {}).update({"title": "8.1 Noche \U0001F174", "album": "Club Mix (Deluxe Edition)"})
    grab_modal("16_parentesis")
    w.open_strip_parens(hp)
    wait(300)
    w.pending.pop(hp[0], None)
    w.mark_items()
    # dos archivos que quedarían con el mismo nombre: no se renombra el segundo y se avisa en la tabla
    dd = os.path.join(root, "Choque")
    os.makedirs(dd, exist_ok=True)
    srcf = hp[0]
    for n_ in ("Tony Rosado - Ya Te Olvide.mp3", "13. Tony Rosado - Ya Te Olvide.mp3"):
        shutil.copy(srcf, os.path.join(dd, n_))
    w.load_folder(dd)
    wait(500)
    errs = []
    _wq = mm.QMessageBox.warning
    mm.QMessageBox.warning = staticmethod(lambda *a, **k: errs.append(a[2] if len(a) > 2 else a))
    def _acc():
        dlg_ = QApplication.activeModalWidget()
        if dlg_ is None:
            QTimer.singleShot(300, _acc)
            return
        tbl = dlg_.findChild(mm.QTableWidget)
        print("choque tabla:", ascii(tbl.item(0, 1).text() if tbl and tbl.rowCount() else None), flush=True)
        dlg_.accept()
    QTimer.singleShot(600, _acc)
    w.open_strip_parens([os.path.join(dd, f) for f in sorted(os.listdir(dd))])
    wait(600)
    mm.QMessageBox.warning = _wq
    print("choque: avisos", len(errs), "archivos", ascii(sorted(os.listdir(dd))), flush=True)
    assert not errs and len(os.listdir(dd)) == 2
except Exception as e:
    print("parentesis error:", ascii(str(e)), flush=True)

# ---------------- prueba general: abrir todo lo que se pueda y anotar los fallos
from PyQt6.QtWidgets import QDialog as _QD


def tops():
    return {id(x): x for x in QApplication.topLevelWidgets() if x.isVisible() and x is not w}


def smoke(name, fn, keep=False):
    before = set(tops())
    try:
        fn()
    except Exception:
        print("FALLO", name, ascii(traceback.format_exc()), flush=True)
    wait(900)
    new = [x for k, x in tops().items() if k not in before]
    for i, x in enumerate(new):
        try:
            x.grab().save(os.path.join(OUT, f"s_{name}_{i}.png"))
        except Exception:
            pass
        if not keep:
            try:
                x.close()
            except Exception:
                pass
    print("ok", name, len(new), flush=True)


w.load_folder(first)
wait(800)
w.list.clearSelection()
for r in range(min(3, w.list.count())):
    w.list.item(r).setSelected(True)
w.on_select()
wait(500)
for nm in ("open_report", "open_dupes", "open_organize", "open_tags_from_name", "open_normalize", "open_batch_genres",
           "open_fx", "convert_selected", "open_spectrum", "open_ytdl", "show_about", "show_guide", "open_upscale",
           "open_meta_ai", "open_folders_by", "open_navidrome", "open_acoustid", "open_album_match"):
    f = getattr(w, nm, None)
    if f is None:
        print("NO EXISTE", nm, flush=True)
        continue
    smoke(nm, f)
try:
    w.close_spectrum()
except Exception:
    pass
smoke("whats_new", lambda: w.show_whats_new(True))
smoke("atajos", w.show_shortcuts)
smoke("fold_off", lambda: w.set_meta_open(False))
shot(w, "s_plegado")
smoke("fold_on", lambda: w.set_meta_open(True))
smoke("drawer", lambda: w.set_trees_mode("drawer"))
shot(w, "s_cajon")
smoke("drawer_off", lambda: w.set_trees_mode("normal"))
smoke("tree2_on", lambda: w.act_tree2.setChecked(True))
shot(w, "s_dos_arboles")
smoke("tree2_off", lambda: w.act_tree2.setChecked(False))
smoke("mobile", lambda: w.set_player_style("mobile"))
shot(w, "s_movil")
smoke("classic", lambda: w.set_player_style("classic"))
# guardar una etiqueta y renombrar / mover un archivo
try:
    p0 = w.list.item(0).data(mm.PATH_ROLE)
    w.pending.setdefault(p0, {})["comment"] = "prueba"
    w.save_all()
    wait(800)
    print("guardado comentario:", ascii(mm.read_tags(p0).get("comment")), flush=True)
    w.do_renames([(p0, "00. Prueba renombrada")])
    wait(800)
    newp = os.path.join(os.path.dirname(p0), "00. Prueba renombrada.mp3")
    print("renombrado:", os.path.exists(newp), flush=True)
    dst = os.path.join(root, "House")
    w.move_items([newp], dst)
    wait(1200)
    print("movido:", os.path.exists(os.path.join(dst, "00. Prueba renombrada.mp3")), flush=True)
except Exception:
    print("FALLO archivos", ascii(traceback.format_exc()), flush=True)
# mover muchas canciones a la vez (como arrastrarlas al árbol)
try:
    lote = os.path.join(root, "Lote")
    os.makedirs(lote, exist_ok=True)
    src0 = os.path.join(first, sorted(os.listdir(first))[0])
    for i in range(45):
        shutil.copy2(src0, os.path.join(lote, f"{i:02d}. Cancion de prueba {i}.mp3"))
    dest = os.path.join(root, "Destino")
    os.makedirs(dest, exist_ok=True)
    w.refresh_trees()
    w.load_folder(lote)
    wait(2500)   # que empiecen las miniaturas, como en la vida real
    w.list.selectAll()
    sel = w.selected_all_paths()
    print("seleccionadas:", len(sel), flush=True)
    w.tree.dropped.emit(sel, dest)
    wait(6000)
    print("movidas:", len(os.listdir(dest)), "quedan:", len(os.listdir(lote)), flush=True)
    # deshacer el movimiento (vuelven las 45)
    w.undo_fs()
    wait(1500)
    print("tras deshacer:", "destino:", len(os.listdir(dest)), "lote:", len(os.listdir(lote)), flush=True)
    # guardar muchos cambios a la vez (en segundo plano con barra)
    w.load_folder(lote)
    wait(1500)
    fl = list(w._all_files)[:20]
    for i, pth in enumerate(fl):
        w.pending.setdefault(pth, {})["comment"] = f"prueba {i}"
    t0 = time.perf_counter()
    warns = []
    _old_warn = mm.QMessageBox.warning
    mm.QMessageBox.warning = staticmethod(lambda *a, **k: warns.append(a[1:3]))
    _old_wt = mm.write_tags
    import edit_mixin as _em
    _em.write_tags = lambda *a, **k: (time.sleep(0.05), _old_wt(*a, **k))[1]   # como FLAC con portada: más lento
    QTimer.singleShot(150, w.save_all)    # un segundo «Guardar» (doble clic) mientras el primero está en curso
    w.save_all()
    wait(800)
    _em.write_tags = _old_wt
    mm.QMessageBox.warning = _old_warn
    print("guardar dos veces: avisos", len(warns), ascii(warns[:1])[:200], flush=True)
    assert not warns
    print("guardado en lote:", round(time.perf_counter() - t0, 1), "s; pendientes:", len(w.pending),
          "comentario:", ascii(mm.read_tags(fl[7]).get("comment")), flush=True)
    # renombrar y deshacer
    w.do_renames([(fl[0], "Renombrada para deshacer")])
    wait(800)
    ren = os.path.exists(os.path.join(lote, "Renombrada para deshacer.mp3"))
    w.undo_fs()
    wait(800)
    print("renombrar/deshacer:", ren, os.path.exists(fl[0]), flush=True)
    # atajos de música: AvPág / RePág
    w.play_file(fl[2])
    wait(800)
    w.list.setFocus()
    QTest.keyClick(w.list, Qt.Key.Key_PageDown)
    wait(800)
    a1 = os.path.basename(w.playing_path)
    QTest.keyClick(w.list, Qt.Key.Key_PageUp)
    wait(800)
    a2 = os.path.basename(w.playing_path)
    w.search.setFocus()
    QTest.keyClick(w.search, Qt.Key.Key_PageDown)
    wait(500)
    print("atajos:", ascii(os.path.basename(fl[2])), "->", ascii(a1), "->", ascii(a2), "escribiendo no cambia:",
          os.path.basename(w.playing_path) == a2, flush=True)
    w.list.setFocus()
    w.cfg.setValue("hk_next", "F8")
    w.music_keys.load()
    QTest.keyClick(w.list, Qt.Key.Key_F8)
    wait(700)
    print("atajo cambiado a F8:", ascii(os.path.basename(w.playing_path)), flush=True)
    w.cfg.remove("hk_next")
    w.music_keys.load()
    # atajos en todo Windows: se simula la tecla a nivel del sistema, con el foco en un cuadro de texto
    import ctypes
    w.play_file(fl[5])
    wait(900)
    w.search.setFocus()
    print("globales registrados:", sorted(w.music_keys.registered), "fallidos:", w.music_keys.failed, flush=True)
    ctypes.windll.user32.keybd_event(0x22, 0, 0, 0)
    ctypes.windll.user32.keybd_event(0x22, 0, 2, 0)
    wait(1200)
    g1 = os.path.basename(w.playing_path)
    ctypes.windll.user32.keybd_event(0x21, 0, 0, 0)
    ctypes.windll.user32.keybd_event(0x21, 0, 2, 0)
    wait(1200)
    print("global AvPag/RePag:", ascii(os.path.basename(fl[5])), "->", ascii(g1), "->", ascii(os.path.basename(w.playing_path)), flush=True)
    # una pulsación con las dos vías activas debe contar UNA vez
    b0 = os.path.basename(w.playing_path)
    ctypes.windll.user32.keybd_event(0x22, 0, 0, 0)
    wait(120)
    ctypes.windll.user32.keybd_event(0x22, 0, 2, 0)
    wait(1200)
    b1 = os.path.basename(w.playing_path)
    # como en un juego que bloquea los atajos: sin registro de Windows, solo la lectura directa del teclado
    for act in list(w.music_keys.registered):
        ctypes.windll.user32.UnregisterHotKey(int(w.winId()), w.music_keys.IDS[act])
    ctypes.windll.user32.keybd_event(0x22, 0, 0, 0)
    wait(150)
    ctypes.windll.user32.keybd_event(0x22, 0, 2, 0)
    wait(1200)
    b2 = os.path.basename(w.playing_path)
    print("una pulsacion = un salto:", ascii(b0), "->", ascii(b1), "| sin registro (como en un juego):", ascii(b2),
          "sondeo activo:", w.music_keys.poll.isActive(), flush=True)
    w.player.stop()
    wait(500)
    print("sin musica, teclas libres:", w.music_keys.registered == {}, flush=True)
    import secret
    secret.put(w.cfg, "key_Prueba", "sk-secreta-123")
    raw = str(w.cfg.value("key_Prueba", ""))
    print("clave cifrada:", raw.startswith("dpapi:"), "sk-secreta" not in raw, "se lee:", secret.get(w.cfg, "key_Prueba") == "sk-secreta-123",
          "vieja sin cifrar se lee:", secret.unprotect("clave-vieja") == "clave-vieja", flush=True)
    w.cfg.remove("key_Prueba")
    print("novedades:", len(mm.CHANGELOG), mm.CHANGELOG[0][0], flush=True)
    smoke("ajustes atajos", lambda: w.open_settings("atajos"), "s_ajustes_atajos")
    smoke("primeros pasos", w.show_welcome, "s_bienvenida")
    smoke("reportar", w.report_problem, "s_reportar")
except Exception:
    print("FALLO lote", ascii(traceback.format_exc()), flush=True)
# cortar: quedan medio transparentes
try:
    w.load_folder(first)
    wait(800)
    w.list.clearSelection()
    for r in (0, 1):
        w.list.item(r).setSelected(True)
    w.clip_set("cut")
    w.list.clearSelection()
    wait(500)
    shot(w, "s_cortar")
    w.set_cut_marks([])
    w.clip = None
except Exception:
    print("FALLO cortar", ascii(traceback.format_exc()), flush=True)
# portada no cuadrada: ventanita para recortar
try:
    rect_dir = os.path.join(root, "Rectangular")
    os.makedirs(rect_dir, exist_ok=True)
    rp = os.path.join(rect_dir, "01. Portada larga.mp3")
    shutil.copy2(src0, rp)
    im = QImage(712, 1000, QImage.Format.Format_RGB32)
    pp = QPainter(im)
    g = QLinearGradient(0, 0, 0, 1000)
    g.setColorAt(0, QColor("#1e3c72"))
    g.setColorAt(1, QColor("#e94057"))
    pp.fillRect(im.rect(), g)
    pp.setPen(QColor("white"))
    f = QFont("Segoe UI", 60)
    f.setBold(True)
    pp.setFont(f)
    pp.drawText(QRectF(0, 0, 712, 1000), Qt.AlignmentFlag.AlignCenter, "SONIC\nX")
    pp.end()
    ba = QByteArray()
    bf = QBuffer(ba)
    bf.open(QIODevice.OpenModeFlag.WriteOnly)
    im.save(bf, "JPG", 90)
    id3 = ID3(rp)
    id3.delall("APIC")
    id3.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=bytes(ba)))
    id3.save(rp)
    w.load_folder(rect_dir)
    wait(800)
    w.list.clearSelection()
    w.list.item(0).setSelected(True)
    w.on_select()
    import covercrop
    out = covercrop.crop_square(im, 0, 144, 712, 1000)
    print("recorte:", mm.cover_dims(out), flush=True)
    grab_modal("s_recortar")
    w.resize_covers(1000)
    wait(300)
except Exception:
    print("FALLO recortar", ascii(traceback.format_exc()), flush=True)
# FLAC falso (viene de MP3): recomendación en el espectrograma + reparar recortes
try:
    fk = os.path.join(root, "FlacFalso")
    os.makedirs(fk, exist_ok=True)
    tmp3 = os.path.join(fk, "tmp.mp3")
    subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=12:c=pink:a=0.9", "-ac", "2",
                    "-c:a", "libmp3lame", "-b:a", "128k", "-y", tmp3], check=True)
    fl = os.path.join(fk, "01. Cancion convertida.flac")
    subprocess.run([ff, "-loglevel", "error", "-i", tmp3, "-c:a", "flac", "-y", fl], check=True)
    os.remove(tmp3)
    w.load_folder(fk)
    wait(800)
    w.list.clearSelection()
    w.list.item(0).setSelected(True)
    w.on_select()
    w.open_spectrum()
    wait(9000)
    shot(w, "s_espectro_falso")
    try:
        sp = w.spec_pane.findChild(QWidget, None)
    except Exception:
        pass
    import repair
    jobs = [(fl, os.path.join(fk, "01. Cancion convertida (reparada).flac"), False)]
    rw = repair.RepairWorker(jobs)
    res = []
    rw.step.connect(lambda i, o, e: res.append((o, e)))
    rw.run()
    print("reparar:", ascii(res), flush=True)
    import spectro
    r = spectro.analyze(fl)
    tip = spectro.fake_lossless_tip(r)
    print("falso128:", round(r["cutoff"]), r["steep"], ascii(r["verdict"]), r.get("mp3_kbps"), flush=True)
    assert r["verdict"].startswith("Falso") and 15500 < r["cutoff"] < 17500 and r.get("mp3_kbps") == 192
    # CD real con agudos débiles pero continuos (antes salía «Sospechoso»)
    cd = os.path.join(fk, "cd_real.flac")
    subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=12:c=pink:a=0.5", "-af",
                    "lowpass=f=4000:p=2,lowpass=f=9000:p=2", "-ac", "2", "-c:a", "flac", "-y", cd], check=True)
    r = spectro.analyze(cd)
    print("cd real:", round(r["cutoff"]), r["steep"], ascii(r["verdict"]), flush=True)
    assert not r["verdict"].startswith("Falso") and not spectro.fake_lossless_tip(r)
    # muro en 20.9 kHz (filtro del estudio, como «Follow» de Martin Garrix): no es un MP3
    subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=12:c=pink:a=0.4:r=44100", "-af",
                    "firequalizer=gain='if(lt(f,20900),0,-130)':delay=0.05:accuracy=5", "-ac", "2", "-c:a", "flac", "-y", cd],
                   check=True)
    r = spectro.analyze(cd)
    print("muro 20.9:", round(r["cutoff"]), round(r["wall_hi"]), ascii(r["verdict"]), flush=True)
    assert r["verdict"].startswith("Alta") and not spectro.fake_lossless_tip(r)
    # MP3 de 320 pasado a FLAC: «posible», sin botón de convertir
    t3 = os.path.join(fk, "t320.mp3")
    subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=12:c=pink:a=0.5:r=44100", "-ac", "2",
                    "-c:a", "libmp3lame", "-b:a", "320k", "-y", t3], check=True)
    subprocess.run([ff, "-loglevel", "error", "-i", t3, "-c:a", "flac", "-y", cd], check=True)
    r = spectro.analyze(cd)
    print("falso320:", round(r["cutoff"]), ascii(r["verdict"]), r["level"], flush=True)
    assert r["level"] == "posible" and not spectro.fake_lossless_tip(r)
    # canción bajita hecha de golpes (como «La Rana Kullayki»): MP3 128 → FLAC 48 kHz
    rc = os.path.join(fk, "real_golpes.flac")
    subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=16:c=pink:a=0.02:r=44100", "-f", "lavfi",
                    "-i", "anoisesrc=d=16:c=white:a=0.9:r=44100", "-filter_complex",
                    "[0]lowpass=f=2500:p=2[b];[1]volume='if(lt(mod(t,0.23),0.004),1,0)':eval=frame[c];"
                    "[b][c]amix=inputs=2:normalize=0", "-ac", "2", "-c:a", "flac", "-y", rc], check=True)
    subprocess.run([ff, "-loglevel", "error", "-i", rc, "-c:a", "libmp3lame", "-b:a", "128k", "-y", t3], check=True)
    subprocess.run([ff, "-loglevel", "error", "-i", t3, "-ar", "48000", "-c:a", "flac", "-y", cd], check=True)
    r1, r2 = spectro.analyze(cd), spectro.analyze(rc)
    print("golpes:", round(r1["cutoff"]), ascii(r1["verdict"]), "| real:", round(r2["cutoff"]), ascii(r2["verdict"]), flush=True)
    assert r1["verdict"].startswith("Falso") and not r2["verdict"].startswith("Falso")
    os.remove(rc)
    os.remove(t3)
    os.makedirs(os.path.join(root, "HiRes"), exist_ok=True)
    os.replace(cd, os.path.join(root, "HiRes", "02. Posible 320.flac"))   # sale en la captura s_espectro_hires
    w.close_spectrum()
    w.list.clearSelection()
    w.list.item(0).setSelected(True)
    w.on_select()
    smoke("open_repair", w.open_repair)
except Exception:
    print("FALLO flac falso", ascii(traceback.format_exc()), flush=True)
# Hi-Res real con contenido hasta 36 kHz: no debe salir «Sospechoso»; niveles medidos por canal
try:
    import spectro
    hr = os.path.join(root, "hires36.flac")
    subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=8:c=pink:a=0.9:r=72000", "-ar", "96000",
                    "-ac", "2", "-sample_fmt", "s32", "-c:a", "flac", "-y", hr], check=True)
    r = spectro.analyze(hr)
    print("hires:", r["sr"], round(r["cutoff"]), "pico %.2f" % r["peak"], "clip %.3f" % r["clipped"], ascii(r["verdict"]),
          "tip:", bool(spectro.fake_lossless_tip(r)), flush=True)
    assert "Hi-Res real" in r["verdict"] and not spectro.fake_lossless_tip(r) and r["peak"] <= 0.01
    assert r["level"] == "hires" and spectro.LEVEL_COLOR["hires"] != spectro.LEVEL_COLOR["alta"]
    hd = os.path.join(root, "HiRes")
    os.makedirs(hd, exist_ok=True)
    hr2 = os.path.join(hd, "01. Hi-Res real.flac")
    os.replace(hr, hr2)
    w.load_folder(hd)
    wait(800)
    w.list.selectAll()
    w.on_select()
    w.open_spectrum()
    wait(14000)
    shot(w, "s_espectro_hires")
    try:
        from PyQt6.QtWidgets import QScrollArea
        import spectro as _sp
        dl = w.spec_pane if hasattr(w.spec_pane, "cards") else w.spec_pane.findChild(_sp.SpectrumDialog)
        card = dl.cards[-1]
        for sa in w.spec_pane.findChildren(QScrollArea):
            if sa.widget() is not None and sa.widget().isAncestorOf(card):
                sa.verticalScrollBar().setValue(card.mapTo(sa.widget(), card.rect().topLeft()).y())
        wait(800)
        shot(w, "s_espectro_posible")
    except Exception:
        print("FALLO posible", ascii(traceback.format_exc()), flush=True)
    w.close_spectrum()
except Exception:
    print("FALLO hires", ascii(traceback.format_exc()), flush=True)
# buscar en una carpeta grande con subcarpetas (modo iconos)
try:
    big = os.path.join(root, "Grande")
    for k in range(6):
        d = os.path.join(big, f"Sub {k}")
        os.makedirs(d, exist_ok=True)
        for i in range(600):
            nm = f"{i:03d}. Artista {k} - " + ("Tame Impala tema" if (i * 7 + k) % 23 == 0 else "Otra cancion") + f" {i}.mp3"
            try:
                os.link(src0, os.path.join(d, nm))
            except OSError:
                shutil.copy2(src0, os.path.join(d, nm))
    w.chk_sub.setChecked(True)
    w.set_view_mode("icons")
    w.load_folder(big)
    wait(1500)
    print("grande:", w.list.count(), "canciones", flush=True)
    for q in ("t", "ta", "tam", "tame", "tam", "tame"):
        t0 = time.perf_counter()
        w.apply_filter(q)
        QApplication.processEvents()
        print("filtro", q, w.list.count(), "en", round((time.perf_counter() - t0) * 1000), "ms", flush=True)
    t0 = time.perf_counter()
    w.apply_filter("")
    QApplication.processEvents()
    print("quitar filtro", w.list.count(), "en", round((time.perf_counter() - t0) * 1000), "ms", flush=True)
    w.search.setText("otra")
    wait(1200)
    print("busqueda amplia:", w.list.count(), "scroll max:", w.list.verticalScrollBar().maximum(), flush=True)
    shot(w, "s_busqueda_amplia")
    w.search.setText("tame")
    wait(1200)
    vis = [w.list.item(r) for r in range(w.list.count()) if not w.list.item(r).isHidden()]
    rects = [w.list.visualItemRect(x) for x in vis]
    print("busqueda grande:", len(vis), "visibles; primeras posiciones:", [(r.x(), r.y()) for r in rects[:6]],
          "scroll max:", w.list.verticalScrollBar().maximum(), flush=True)
    shot(w, "s_busqueda_grande")
    tgt = vis[3].data(mm.PATH_ROLE)
    w.go_to_folder(tgt)
    wait(1200)
    print("ir a carpeta:", ascii(os.path.basename(w.current_dir or "")), "busqueda:", ascii(w.search.text()),
          "seleccion ok:", w.selected_paths() == [tgt], flush=True)
    shot(w, "s_ir_carpeta")
    w.search.clear()
    wait(500)
    w.chk_sub.setChecked(False)
except Exception:
    print("FALLO busqueda grande", ascii(traceback.format_exc()), flush=True)
# eliminar varias carpetas grandes (en segundo plano)
try:
    dels = []
    for k in range(3):
        d = os.path.join(root, f"Borrar {k}")
        os.makedirs(d, exist_ok=True)
        for i in range(40):
            shutil.copy2(src0, os.path.join(d, f"{i:02d}.mp3"))
        dels.append(d)
    w.refresh_trees()
    wait(800)
    w.cfg.setValue("confirm_delete", 0)
    t0 = time.time()
    w.delete_paths(dels)
    t1 = time.time()
    for _ in range(300):
        if not any(os.path.exists(d) for d in dels):
            break
        wait(100)
    print("borrar: la llamada tardó %.2f s, todo borrado en %.1f s, quedan: %d" % (t1 - t0, time.time() - t0,
          sum(os.path.exists(d) for d in dels)), flush=True)
except Exception:
    print("FALLO borrar", ascii(traceback.format_exc()), flush=True)
# copiar / pegar metadatos
try:
    w.load_folder(first)
    wait(600)
    w.list.clearSelection()
    w.list.item(0).setSelected(True)
    w.on_select()
    w.copy_meta()
    print("clip:", sorted((w.meta_clip or {}).get("tags", {}).items())[:3], "portada:", bool((w.meta_clip or {}).get("cover")), flush=True)
    w.list.clearSelection()
    for r in (1, 2):
        w.list.item(r).setSelected(True)
    w.on_select()
    grab_modal("s_pegar_meta")
    w.paste_meta()
    wait(300)
except Exception:
    print("FALLO metadatos", ascii(traceback.format_exc()), flush=True)
# búsqueda activa y cambio de carpeta
try:
    w.load_folder(first)
    wait(600)
    w.search.setText("medianoche")
    wait(600)
    shot(w, "s_busqueda")
    print("barra busqueda visible:", w.filter_bar.isVisible(), ascii(w.filter_lbl.text()), flush=True)
    w.load_folder(os.path.join(root, "House", "DJ Kora"))
    wait(600)
    print("busqueda tras cambiar carpeta:", ascii(w.search.text()), "barra:", w.filter_bar.isVisible(),
          "visibles:", sum(not w.list.item(r).isHidden() for r in range(w.list.count())), flush=True)
except Exception:
    print("FALLO busqueda", ascii(traceback.format_exc()), flush=True)
# textos sin traducir en inglés
try:
    w.set_language("en")
    wait(1500)
    shot(w, "s_ingles")
    import re as _re
    from PyQt6.QtWidgets import QAbstractButton, QLabel as _QL
    from PyQt6.QtGui import QAction as _QA
    left = set()
    sp = _re.compile(r"[ñáéíóú¿¡]|\b(de|la|las|los|una|canci|carpeta|elige|pulsa|sin|con)\b", _re.I)
    for x in w.findChildren(QAbstractButton) + w.findChildren(_QL):
        for t in (x.text(), x.toolTip()):
            t = _re.sub(r"<[^>]+>", "", t or "")
            if t and sp.search(t) and not x.window().isHidden():
                left.add(t[:90])
    for a in w.findChildren(_QA):
        for t in (a.text(), a.toolTip()):
            if t and sp.search(t):
                left.add(t[:90])
    for t in sorted(left):
        print("SIN TRADUCIR:", ascii(t), flush=True)
    w.set_language("es")
    wait(800)
except Exception:
    print("FALLO idioma", ascii(traceback.format_exc()), flush=True)

# reproductor del editor (panel de la derecha) con el diseño nuevo
try:
    w.chk_sub.setChecked(False)
    w.search.clear()
    w.load_folder(first)
    wait(600)
    print("barra clasica visible:", w.player_bar.isVisible(), "estilo:", w.player_style, flush=True)
    QTest.mouseClick(w.btn_phone, Qt.MouseButton.LeftButton)
    wait(900)
    w.play_file(list(w._all_files)[1])
    wait(1500)
    if w.player is not None:
        w.player.setPosition(1500)
        w.player.pause()
    wait(1200)
    inn = w.mobile.inner
    print("panel:", w.mobile.isVisible(), inn.isVisible(), inn.width(), inn.height(), inn.S, ascii(inn.title.text()),
          ascii(inn.cap2.text()), flush=True)
    shot(w, "s_panel_editor")
    inn.set_cover_mode("card")
    shot(w.mobile, "s_panel_tarjeta")
    inn.set_cover_mode("full")
    shot(w.mobile, "s_panel_extendida")
    inn.set_cover_mode("fit")
    QTest.mouseClick(inn.a_queue, Qt.MouseButton.LeftButton)
    for _ in range(120):
        wait(250)
        if inn.lib.loaded:
            break
    wait(1200)
    shot(w.mobile, "s_panel_cola")
    print("panel cola:", len(inn.lib.files), flush=True)
    QTest.mouseClick(inn.a_queue, Qt.MouseButton.LeftButton)
    inn.toggle_lyrics()
    shot(w.mobile, "s_panel_letra")
    inn.toggle_lyrics()
    w.resize(1366, 620)
    wait(700)
    shot(w.mobile, "s_panel_bajo")
    w.resize(1366, 768)
    wait(500)
    QTest.mouseClick(inn.b_compact, Qt.MouseButton.LeftButton)
    wait(1200)
    print("separado (dos ventanas):", w.mini is not None and w.mini.isVisible(), "editor visible:", w.isVisible(),
          "panel cerrado:", not w.mobile.isVisible(), "detached:", w.mini_detached, flush=True)
    wait(600)
    QTest.mouseClick(w.mini.a_edit, Qt.MouseButton.LeftButton)
    wait(800)
    print("editar desde separado: sigue abierto:", w.mini.isVisible(), "seleccion:", len(w.selected_paths()), flush=True)
    w.set_mini_detached(False)
    wait(500)
    print("esconder editor:", not w.isVisible(), w.mini.isVisible(), flush=True)
    w.set_mini_detached(True)
    wait(500)
    print("mostrar editor otra vez:", w.isVisible(), w.mini.isVisible(), flush=True)
    w.exit_mini()
    wait(500)
    print("unido de nuevo:", w.isVisible(), not w.mini.in_use(), flush=True)
    w.mobile.open_panel()
    wait(900)
    wait(600)
    QTest.mouseClick(inn.b_down, Qt.MouseButton.LeftButton)
    wait(700)
    print("panel cerrado:", not w.mobile.isVisible(), flush=True)
    QTest.mouseClick(w.btn_phone, Qt.MouseButton.LeftButton)
    wait(900)
    o1 = w.mobile.isVisible()
    QTest.mouseClick(w.btn_phone, Qt.MouseButton.LeftButton)
    wait(900)
    print("boton celular abre/cierra:", o1, not w.mobile.isVisible(), flush=True)
    QTest.mouseClick(w.pl_fab, Qt.MouseButton.LeftButton)
    for _ in range(60):
        wait(250)
        if inn.lib.loaded:
            break
    wait(800)
    print("boton redondo abre la biblioteca:", "boton de la barra quitado:", not w.btn_list.isVisible(), w.mobile.isVisible(), inn.lib.isVisible(), len(inn.lib.files), flush=True)
    R = mm.Qt.ItemDataRole.UserRole
    kinds = lambda: [inn.lib.list.item(i).data(R) for i in range(min(6, inn.lib.list.count()))]
    print("boton redondo escondido con el panel abierto:", not w.pl_fab.isVisible(), flush=True)
    # se abre donde está la canción que suena
    cur = w.playing_path
    vis = [inn.lib.list.itemAt(10, y) for y in range(10, inn.lib.list.viewport().height(), 20)]
    print("canción que suena a la vista:", any(it is not None and it.data(R + 1) == cur for it in vis), flush=True)
    # reproducir una carpeta entera
    inn.lib.set_tab("folders")
    rit = next(inn.lib.list.item(i) for i in range(inn.lib.list.count())
               if os.path.normcase(inn.lib.list.item(i).data(R + 1) or "") == os.path.normcase(os.path.normpath(root)))
    inn.lib.on_click(rit)
    wait(400)
    sub = next(inn.lib.list.item(i) for i in range(inn.lib.list.count()) if inn.lib.list.item(i).data(R + 2) == "Folk andino")
    inn.lib.on_click(sub)
    wait(400)
    print("dentro de carpeta:", kinds(), ascii(inn.lib.list.item(0).data(R + 2)), ascii(inn.lib.list.item(0).data(R + 3)), flush=True)
    shot(w.mobile, "s_lib_reproducir_carpeta")
    inn.lib.on_click(inn.lib.list.item(0))
    wait(1000)
    print("reproducir carpeta:", ascii(os.path.basename(w.playing_path)), "lista:", len(w.mini_seq or []), ascii(inn.cap2.text()), flush=True)
    QTest.mouseClick(inn.lib.b_queue, Qt.MouseButton.LeftButton)
    wait(500)
    print("en reproduccion:", ascii(inn.lib.h_title.text()), inn.lib.list.count(), ascii(inn.lib.h_sub.text()), flush=True)
    shot(w.mobile, "s_lib_en_reproduccion")
    QTest.mouseClick(inn.lib.b_queue, Qt.MouseButton.LeftButton)
    wait(300)
    shot(w, "s_barra_lista")
    w.mobile.close_panel()
    wait(900)
    print("panel cerrado, boton redondo de vuelta en la esquina:", w.pl_fab.isVisible(),
          w.pl_fab.x() + w.pl_fab.width() + 16 == w.centralWidget().width(), flush=True)
    w.enter_mini(True)
    wait(800)
    shot(w.mini, "s_mini_x")
    QTest.mouseClick(w.mini.b_x, Qt.MouseButton.LeftButton)
    wait(700)
    print("X del reproductor separado:", not w.mini.in_use(), w.isVisible(), flush=True)
    QTest.mouseClick(w.btn_mini, Qt.MouseButton.LeftButton)
    wait(1000)
    shot(w.mini.compact, "s_compacto_x")
    QTest.mouseClick(w.mini.compact.b_x, Qt.MouseButton.LeftButton)
    wait(700)
    print("X de la ventanita:", not w.mini.in_use(), w.isVisible(), flush=True)
    QTest.mouseClick(w.btn_mini, Qt.MouseButton.LeftButton)
    wait(1000)
    print("boton ventana:", w.mini.compact.isVisible(), "editor visible:", w.isVisible(), "completo:", w.mini.isVisible(), flush=True)
    shot(w, "s_barra_clasica")
    QTest.mouseClick(w.btn_mini, Qt.MouseButton.LeftButton)
    wait(800)
    print("boton ventana otra vez (cierra):", not w.mini.in_use(), w.isVisible(), flush=True)
    # tras usar el modo ventana, separar desde el modo celular debe abrir el reproductor COMPLETO
    QTest.mouseClick(w.btn_phone, Qt.MouseButton.LeftButton)
    wait(900)
    QTest.mouseClick(inn.b_compact, Qt.MouseButton.LeftButton)
    wait(1000)
    print("separar tras modo ventana: completo:", w.mini.isVisible(), "portada:", w.mini.compact.isVisible(), "editor:", w.isVisible(), flush=True)
    w.exit_mini()
    wait(500)
    QTest.mouseClick(w.btn_phone, Qt.MouseButton.LeftButton)
    wait(900)
    QTest.mouseClick(inn.b_solo, Qt.MouseButton.LeftButton)
    wait(1000)
    print("solo reproductor: completo:", w.mini.isVisible(), "portada:", w.mini.compact.isVisible(), "editor:", w.isVisible(), flush=True)
    w.exit_mini()
    wait(500)
    w.set_player_style("classic")
    wait(500)
except Exception:
    print("FALLO panel", ascii(traceback.format_exc()), flush=True)

# modo reproductor (diseño como la app del celular, con el fondo difuminado)
try:
    w.chk_sub.setChecked(False)
    w.search.clear()
    w.load_folder(first)
    wait(800)
    songs = list(w._all_files)
    w.play_file(songs[1])
    wait(1500)
    if w.player is not None:
        w.player.setPosition(1600)
        w.player.pause()
    w.enter_mini()
    wait(2500)
    mp = w.mini
    print("mini:", mp.isVisible(), "editor visible:", w.isVisible(), "tam:", mp.width(), mp.height(),
          "titulo:", ascii(mp.title.text()), "sub:", ascii(mp.sub.text()), "cap:", ascii(mp.cap2.text()),
          "calidad:", ascii((mp.quality.fmt, mp.quality.detail, mp.quality.lvl)), "onda:", len(mp.wave.levels), flush=True)
    for wd in (mp.title, mp.quality, mp.wave, mp.b_play, mp.bar):
        print("  geo", type(wd).__name__, wd.geometry().getRect(), flush=True)
    shot(mp, "s_mini")
    print("modo portada:", mp.cover_mode, flush=True)
    mp.set_cover_mode("card")
    shot(mp, "s_mini_normal")
    mp.set_cover_mode("full")
    shot(mp, "s_mini_extendida")
    mp.set_cover_mode("fit")
    # solo la portada (ventanita pequeña que se puede agrandar)
    QTest.mouseClick(mp.b_compact, Qt.MouseButton.LeftButton)
    wait(700)
    cp = mp.compact
    print("compacto:", cp.isVisible(), "completo:", mp.isVisible(), cp.width(), cp.height(), flush=True)
    try:   # lo que ve Windows (y Wallpaper Engine): título, artista, portada
        import asyncio

        async def ver():
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M
            m = await M.request_async()
            out = []
            for ses in m.get_sessions():
                pr = await ses.try_get_media_properties_async()
                out.append((pr.title, pr.artist, pr.album_title, pr.thumbnail is not None, int(ses.get_playback_info().playback_status)))
            return out
        import threading
        box = []
        th = threading.Thread(target=lambda: box.append(asyncio.run(ver())))
        th.start()
        while th.is_alive():
            wait(100)
        print("Windows ve:", ascii(box), "smtc ok:", w.media.ok, ascii(w.media.error), flush=True)
    except Exception:
        print("FALLO smtc", ascii(traceback.format_exc()), flush=True)
    QTest.mouseClick(cp.b_vol, Qt.MouseButton.LeftButton)
    wait(300)
    print("volumen en ventanita:", mp.volpop.isVisible(), flush=True)
    mp.volpop.hide()
    shot(cp, "s_compacto")
    t0 = time.perf_counter()
    for k in range(40):
        cp.resize(300 + k * 6, 368 + k * 5)
        cp.repaint()
    print("40 cambios de tamano:", round((time.perf_counter() - t0) * 1000 / 40, 1), "ms cada uno", flush=True)
    cp.resize(460, 380)
    wait(400)
    shot(cp, "s_compacto_grande")
    cp.resize(210, 210)
    wait(400)
    shot(cp, "s_compacto_chico")
    QTest.mouseClick(cp.b_next, Qt.MouseButton.LeftButton)
    wait(1000)
    print("compacto siguiente:", ascii(cp.title_txt), ascii(os.path.basename(w.playing_path)), flush=True)
    QTest.mouseClick(cp.wave, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(cp.wave.width() // 2, 8))
    wait(300)
    t0 = time.perf_counter()
    for i in range(200):
        cp.on_pos(1000 + i * 15)
    QApplication.processEvents()
    print("compacto 200 avisos:", round((time.perf_counter() - t0) * 1000), "ms; bordes:",
          int(cp.edges_at(mm.QPointF(cp.width() - 12, cp.height() - 12)).value), flush=True)
    QTest.keyClick(cp, Qt.Key.Key_Escape)
    wait(600)
    print("de vuelta al completo:", mp.isVisible(), cp.isVisible(), flush=True)
    mp.volpop.open_above(mp.b_vol)
    wait(300)
    mp.volpop.sl.setValue(35)
    print("volumen por barrita:", w.vol.value(), flush=True)
    shot(mp.volpop, "s_volumen")
    mp.volpop.hide()
    mp.toggle_lyrics()
    shot(mp, "s_mini_letra")
    mp.toggle_lyrics()
    QTest.mouseClick(mp.b_next, Qt.MouseButton.LeftButton)
    wait(1200)
    print("siguiente:", ascii(mp.title.text()), ascii(mp.cap2.text()), flush=True)
    QTest.mouseClick(mp.wave, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(mp.wave.width() - 20, 10))
    wait(300)
    mp.change_vol(-10)
    mp.cycle_repeat()
    mp.toggle_shuffle()
    mp.toggle_shuffle()
    mp.cycle_repeat()
    mp.cycle_repeat()
    mp.set_top(True)
    wait(300)
    print("encima:", bool(mp.windowFlags() & Qt.WindowType.WindowStaysOnTopHint), mp.isVisible(), flush=True)
    mp.set_top(False)
    mp.track_changed(None)
    shot(mp, "s_mini_vacio")
    mp.track_changed(w.playing_path)
    t0 = time.perf_counter()
    for _ in range(20):
        mp.repaint()
    print("repintado completo:", round((time.perf_counter() - t0) * 1000 / 20, 1), "ms", flush=True)
    t0 = time.perf_counter()
    for i in range(200):
        mp.on_pos(1000 + i * 15)
    QApplication.processEvents()
    print("200 avisos de posicion:", round((time.perf_counter() - t0) * 1000), "ms", flush=True)
    # biblioteca («Cola»): carpeta principal con muchas subcarpetas
    w.exit_mini()
    w.load_folder(root)
    wait(800)
    w.enter_mini()
    wait(500)
    t0 = time.perf_counter()
    QTest.mouseClick(mp.a_queue, Qt.MouseButton.LeftButton)
    for _ in range(240):
        wait(250)
        if mp.lib.loaded:
            break
    wait(1500)
    mp.lib.list.verticalScrollBar().setValue(900)
    mp.lib.open_for(force=True)
    for _ in range(80):
        wait(250)
        if mp.lib.loaded:
            break
    print("scroll tras revisar:", mp.lib.list.verticalScrollBar().value(), "portadas en memoria:", len(mp.lib.pix), flush=True)
    mp.lib.list.verticalScrollBar().setValue(0)
    wait(600)
    print("biblioteca:", len(mp.lib.files), "canciones en", round(time.perf_counter() - t0, 1), "s; sub:",
          ascii(mp.lib.h_sub.text()), "portadas:", len([1 for v in mp.lib.pix.values() if v is not None]), flush=True)
    shot(mp, "s_lib_canciones")
    mp.lib.set_tab("folders")
    wait(1500)
    print("raices:", [ascii(mp.lib.list.item(i).data(mm.Qt.ItemDataRole.UserRole + 2)) for i in range(mp.lib.list.count())],
          flush=True)
    shot(mp, "s_lib_carpetas")
    rit = next(mp.lib.list.item(i) for i in range(mp.lib.list.count())
               if os.path.normcase(mp.lib.list.item(i).data(mm.Qt.ItemDataRole.UserRole + 1) or "") == os.path.normcase(os.path.normpath(root)))
    mp.lib.on_click(rit)
    wait(1200)
    print("dentro:", ascii(mp.lib.h_title.text()), ascii(mp.lib.h_sub.text()),
          [ascii(mp.lib.list.item(i).data(mm.Qt.ItemDataRole.UserRole + 2)) for i in range(min(9, mp.lib.list.count()))], flush=True)
    shot(mp, "s_lib_carpeta_dentro")
    # se agrega una carpeta nueva con una canción: al volver a abrir la Cola tiene que aparecer
    nd = os.path.join(root, "Nueva Carpeta Test")
    os.makedirs(nd, exist_ok=True)
    shutil.copy2(songs[0], os.path.join(nd, "Cancion nueva.mp3"))
    QTest.mouseClick(mp.a_queue, Qt.MouseButton.LeftButton)
    wait(300)
    QTest.mouseClick(mp.a_queue, Qt.MouseButton.LeftButton)
    for _ in range(80):
        wait(250)
        if mp.lib.loaded:
            break
    print("tras agregar:", "Nueva Carpeta Test" in [os.path.basename(c) for c in mp.lib.children.get(os.path.normpath(root), mp.lib.children.get(root, []))],
          len(mp.lib.files), ascii(mp.lib.h_sub.text()), flush=True)
    shutil.rmtree(nd, ignore_errors=True)
    mp.lib.set_tab("folders")
    mp.lib.set_tab("artists")
    wait(1200)
    shot(mp, "s_lib_artistas")
    arts = [mp.lib.list.item(i) for i in range(mp.lib.list.count())]
    tgt = next((it for it in arts if it.data(mm.Qt.ItemDataRole.UserRole + 1) == "Los Andes Trío"), arts[0])
    mp.lib.on_click(tgt)
    mp.lib.on_click(mp.lib.list.item(1))
    wait(1000)
    print("suena:", ascii(os.path.basename(w.playing_path or "")), "seq:", len(w.mini_seq or []),
          "cap:", ascii(mp.cap2.text()), flush=True)
    shot(mp, "s_lib_artista")
    QTest.mouseClick(mp.a_queue, Qt.MouseButton.LeftButton)
    wait(600)
    shot(mp, "s_mini_tras_lib")
    print("biblioteca cerrada:", not mp.lib.isVisible(), flush=True)
    QTest.keyClick(mp, Qt.Key.Key_Escape)
    wait(800)
    print("Esc muestra el editor:", w.isVisible(), "reproductor sigue:", mp.isVisible(), ascii(mp.b_down.text_), flush=True)
    QTest.mouseClick(mp.b_down, Qt.MouseButton.LeftButton)
    wait(600)
    print("boton Ocultar editor:", not w.isVisible(), mp.isVisible(), ascii(mp.b_down.text_), flush=True)
    shot(mp, "s_mini_boton")
    w.exit_mini()
    wait(800)
    print("volver:", "editor visible:", w.isVisible(), "mini:", mp.isVisible(), flush=True)
    w.set_theme("light")
    wait(600)
    w.enter_mini()
    wait(800)
    shot(mp, "s_mini_tema_claro")
    w.exit_mini()
    w.set_theme("dark")
    wait(600)
    if w.player is not None:
        w.player.stop()
except Exception:
    print("FALLO mini", ascii(traceback.format_exc()), flush=True)

# pantallas grandes: cómo se ve el editor a distintos tamaños
try:
    sc = QApplication.primaryScreen()
    print("pantalla:", sc.geometry().width(), sc.geometry().height(), "dpr", sc.devicePixelRatio(), flush=True)
    w.showNormal()
    w.load_folder(os.path.join(root, "Synthpop", "Aurora Norte"))
    wait(800)
    w.list.clearSelection()
    w.list.item(0).setSelected(True)
    w.on_select()
    for (ww, hh) in [(1500, 840), (1920, 1040), (2560, 1400), (3440, 1400), (1000, 700)]:
        w.setMaximumSize(16777215, 16777215)
        w.resize(ww, hh)
        wait(1500)
        print("tam", ww, hh, "->", w.width(), w.height(), "portada", w.cover_px, w.cover_lbl.width(),
              "columna", w.cover_w.width(), "barra", w.seek.width(), w.viz.width(), "fila", w.bottom_stack.height(), flush=True)
        shot(w, "z_grande_%d" % ww)
    w.resize(3440, 1400)
    wait(1200)
    w.toggle_phone()
    wait(1500)
    shot(w, "z_grande_celular")
    w.toggle_phone()
    wait(800)
    w.resize(1500, 840)
    wait(600)
except Exception:
    print("FALLO grande", ascii(traceback.format_exc()), flush=True)
# clics temblorosos y rebotes del botón del ratón
try:
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtCore import QEvent, QPointF
    w.set_view_mode("list", save=False)
    wait(500)
    L, vp = w.list, w.list.viewport()
    LB, NB, NM = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier

    from PyQt6.QtTest import QTest

    def gesture(p0, p1, ts):
        QTest.mousePress(vp, LB, NM, p0, 20)
        for k in range(1, 5):
            QTest.mouseMove(vp, p0 + (p1 - p0) * k / 4, 10)
        QTest.mouseRelease(vp, LB, NM, p1, 20)
        QApplication.processEvents()

    def run_all(tag):
      L.clearSelection()
      r0 = L.visualItemRect(L.item(0))
      r2 = L.visualItemRect(L.item(2))
      p0 = r0.center()
      p0.setY(r0.bottom() - 2)
      p1 = p0 + type(p0)(3, 8)        # temblor de 8 px que cruza a la canción de abajo
      gesture(p0, p1, 10000)
      n_trem = len(L.selectedItems())
      L.clearSelection()
      gesture(r0.center(), r2.center(), 20000)   # arrastre de verdad hacia abajo: sombrea varias
      n_drag = len(L.selectedItems())
      hits = []
      L.itemDoubleClicked.connect(lambda it: hits.append(1))
      c = L.visualItemRect(L.item(1)).center()
      # QTest separa los clics 500 ms a propósito y PyQt no deja fijar la hora del evento: se simula el reloj
      clock = [1000]
      mm.ClickGuard.ev_ms = staticmethod(lambda e: clock[0])
      QTest.mouseClick(vp, LB, NM, c, 50)
      clock[0] += 10                              # rebote: 10 ms después de soltar
      QTest.mouseDClick(vp, LB, NM, c, 10)
      QTest.mouseRelease(vp, LB, NM, c, 5)
      QApplication.processEvents()
      n_bounce = len(hits)
      clock[0] += 1000
      QTest.mouseClick(vp, LB, NM, c, 50)
      clock[0] += 120                             # doble clic humano: 120 ms
      QTest.mouseDClick(vp, LB, NM, c, 10)
      QTest.mouseRelease(vp, LB, NM, c, 5)
      QApplication.processEvents()
      mm.ClickGuard.ev_ms = staticmethod(lambda e: e.timestamp())
      n_real = len(hits) - n_bounce
      w.stop_play()
      print("clics", tag, "temblor", n_trem, "arrastre", n_drag, "rebote", n_bounce, "doble", n_real, flush=True)
      return n_trem, n_drag, n_bounce, n_real
    import core as _core, widgets as _wid
    _core.CLICK_SLOP, _wid.CHATTER_MS = 0, 0      # como antes de la 2.35
    old = run_all("antes")
    _core.CLICK_SLOP, _wid.CHATTER_MS = 14, 30
    n_trem, n_drag, n_bounce, n_real = run_all("ahora")
    assert n_trem == 1 and n_drag >= 3 and n_bounce == 0 and n_real == 1
    # empezar a sombrear sin querer y salir hacia las carpetas: se convierte en arrastre
    drags = []
    L.begin_drag = lambda it: drags.append((it.text(), sorted(x.text() for x in L.selectedItems())))

    def path_moves(p0, pts):
        QTest.mousePress(vp, LB, NM, p0, 20)
        for pt in pts:
            QTest.mouseMove(vp, pt, 10)
        QTest.mouseRelease(vp, LB, NM, pts[-1], 20)
        QApplication.processEvents()
    P = type(L.visualItemRect(L.item(0)).center())
    L.clearSelection()
    c0 = L.visualItemRect(L.item(0)).center()
    rh = L.visualItemRect(L.item(0)).height()
    path_moves(c0, [c0 + P(-3, 9), c0 + P(-4, 18), c0 + P(-60, 20), c0 + P(-c0.x() - 40, 22)])
    d1 = drags[-1] if drags else None
    L.clearSelection()
    path_moves(c0, [c0 + P(0, 10), c0 + P(0, rh * 2), c0 + P(0, rh * 3), c0 + P(-c0.x() - 40, rh * 3)])
    d2 = drags[-1] if len(drags) >= 2 else None
    L.clearSelection()
    path_moves(c0, [c0 + P(-8, 6), c0 + P(-22, 16), c0 + P(-40, 26)])   # en diagonal hacia las carpetas
    d3 = drags[-1] if len(drags) >= 3 else None
    del L.begin_drag
    print("arrastres:", ascii(d1), "|", ascii(d2), "|", ascii(d3), flush=True)
    assert d1 and len(d1[1]) == 1 and d1[1][0] == d1[0]
    assert d2 and len(d2[1]) >= 3
    assert d3 and len(d3[1]) == 1
    w.set_view_mode("icons", save=False)
    wait(500)
    # modo iconos: arrastrar una canción ya elegida hacia abajo no debe elegir otras ni hacer bajar la lista
    from PyQt6.QtGui import QCursor

    class FakeDrag:
        def __init__(self, *a):
            pass

        def setMimeData(self, *a):
            pass

        def setPixmap(self, *a):
            pass

        def exec(self, *a):
            QCursor.setPos(vp.mapToGlobal(vp.rect().bottomLeft()) + type(vp.rect().center())(60, 12))
            wait(700)   # en un arrastre real la lista no recibe movimientos del ratón: solo corre su temporizador
            return Qt.DropAction.IgnoreAction
    _old_drag = mm.QDrag
    import widgets as _wid2
    _old_drag = _wid2.QDrag
    _wid2.QDrag = FakeDrag
    w.load_folder(os.path.join(root, "Lote"))
    wait(1500)
    L.clearSelection()
    L.verticalScrollBar().setValue(0)
    it0 = L.item(0)
    it0.setSelected(True)
    c0 = L.visualItemRect(it0).center()
    QTest.mouseClick(vp, LB, NM, c0, 50)
    wait(200)
    sb0 = L.verticalScrollBar().value()
    QTest.mousePress(vp, LB, NM, c0, 400)
    for k in range(1, 6):
        QTest.mouseMove(vp, c0 + type(c0)(2, k * 12), 15)
    QTest.mouseRelease(vp, LB, NM, c0 + type(c0)(2, 60), 20)
    wait(300)
    _wid2.QDrag = _old_drag
    nsel, sb1 = len(L.selectedItems()), L.verticalScrollBar().value()
    print("arrastre iconos: elegidas", nsel, "desplazamiento", sb0, "->", sb1, flush=True)
    w.load_folder(os.path.join(root, "Synthpop", "Aurora Norte"))
    wait(800)
    assert nsel == 1 and sb1 == sb0
except Exception:
    print("FALLO clics", ascii(traceback.format_exc()), flush=True)
# ---------------- un nombre larguísimo sin espacios no debe ensanchar la columna del árbol
try:
    ln = os.path.join(root, "Largo")
    os.makedirs(ln, exist_ok=True)
    longp = os.path.join(ln, "Bryan_Adams_Have_You_Ever_Really_Loved_A_Woman_From_Don_Juan_DeMarco_Remastered.mp3")
    shutil.copy(next(os.path.join(dp, f) for dp, _, fs in os.walk(root) for f in fs if f.endswith(".mp3")), longp)
    w.toggle_tree2(True)
    w.load_folder(ln)
    wait(500)
    st = w.tree.findItems  # árbol «De»: se elige la carpeta para que el aviso muestre el archivo
    w.list.clearSelection(); w.list.item(0).setSelected(True); w.on_select()
    for it in w.tree.findItems("Largo", Qt.MatchFlag.MatchRecursive):
        w.tree.setCurrentItem(it)
    w.update_xfer()
    wait(400)
    print("columna: aviso", ascii(w.xfer_lbl.text()[:120]), flush=True)
    tot = sum(w.main_split.sizes())
    w.main_split.setSizes([230, tot - 230])
    wait(300)
    print("columna: ancho pedido 230 ->", w.main_split.sizes()[0], "mínimo", w.main_split.widget(0).minimumSizeHint().width(), flush=True)
    shot(w, "s_columna_estrecha")
    assert w.main_split.sizes()[0] <= 300
    w.main_split.setSizes([290, tot - 290])
    w.toggle_tree2(False)
except Exception:
    print("FALLO columna", ascii(traceback.format_exc()), flush=True)

# ---------------- arrastrar carpetas al árbol: desplazamiento suave y confirmación
try:
    T_ = w.tree
    T_.verticalScrollBar().setValue(0)
    for _ in range(2):
        for it in list(T_.all_items())[:60]:
            if it.data(0, mm.PATH_ROLE):
                it.setExpanded(True)
        wait(200)
    T_.setMaximumHeight(140)   # árbol bajito para que haya algo que desplazar
    wait(400)
    sb = T_.verticalScrollBar()
    print("arbol: max desplazamiento", sb.maximum(), flush=True)
    v0 = sb.value()
    T_.dragEnterEvent  # (sin arrastre real: se llama a la lógica del borde directamente)
    T_.drag_edge(T_.viewport().height() - 3)
    wait(250)
    v_wait = sb.value()
    wait(1000)
    v1 = sb.value()
    T_._ds_stop()
    T_.setMaximumHeight(16777215)
    print("arbol: borde ->", v0, "a los 0.25 s", v_wait, "al 1.25 s", v1, flush=True)
    assert v_wait == v0 and 0 < v1 - v0 <= 260
    A_ = os.path.join(root, "ArrastreA"); B_ = os.path.join(root, "ArrastreB")
    os.makedirs(A_, exist_ok=True); os.makedirs(B_, exist_ok=True)
    asked = []
    _ask = w.ask_dir_drop
    w.ask_dir_drop = lambda d, t, c: (asked.append((d, t)), False)[1]   # el usuario pulsa «Cancelar»
    w.defer_move([A_], B_)
    wait(400)
    no_move = os.path.isdir(A_)
    w.ask_dir_drop = lambda d, t, c: (asked.append((d, t)), True)[1]    # pulsa «Mover»
    w.defer_move([A_], B_)
    wait(800)
    w.ask_dir_drop = _ask
    print("arbol: preguntas", len(asked), "cancelado sigue en su sitio", no_move, "movida", os.path.isdir(os.path.join(B_, "ArrastreA")), flush=True)
    assert no_move and os.path.isdir(os.path.join(B_, "ArrastreA")) and len(asked) == 2
except Exception:
    print("FALLO arbol", ascii(traceback.format_exc()), flush=True)

# ---------------- la lista no se mueve al poner una canción; diálogos que caben en la pantalla
try:
    w.load_folder(os.path.join(root, "Muchos") if os.path.isdir(os.path.join(root, "Muchos")) else root)
    wait(800)
    if w.list.count() < 10:
        w.load_folder(os.path.join(root, "Lote"))
        wait(800)
    vs = w.list.verticalScrollBar()
    vs.setValue(vs.maximum() // 2 or vs.maximum())
    wait(300)
    v0 = vs.value()
    w.play_item(w.list.item(w.list.count() - 1))
    wait(400)
    v1 = vs.value()
    w.play_item(w.list.item(0))
    wait(200)
    w.step_play(1, auto=True)
    wait(400)
    v2 = vs.value()
    w.stop_play()
    print("scroll al reproducir:", v0, "->", v1, "->", v2, "max", vs.maximum(), flush=True)
    assert v0 == v1 == v2
    import covercrop
    from PyQt6.QtGui import QImage as _QI, QColor as _QCc
    im = _QI(712, 1000, _QI.Format.Format_RGB32); im.fill(_QCc(90, 30, 140))
    from PyQt6.QtCore import QBuffer as _QB, QByteArray as _QBA
    ba = _QBA(); bf = _QB(ba); bf.open(_QB.OpenModeFlag.WriteOnly); im.save(bf, "PNG")
    cd_ = covercrop.CropDialog(w, bytes(ba), 1000, "prueba")
    QTimer.singleShot(700, lambda: (shot(cd_, "s_recortar_cabe"), print("recortar: ventana", cd_.frameGeometry().getRect(),
                                     "pantalla", (cd_.screen() or app.primaryScreen()).availableGeometry().getRect(), flush=True), cd_.reject()))
    cd_.exec()
    ag = (cd_.screen() or app.primaryScreen()).availableGeometry()
    assert cd_.frameGeometry().bottom() <= ag.bottom() + 1
except Exception:
    print("FALLO scroll/recortar", ascii(traceback.format_exc()), flush=True)

# ---------------- actualizaciones: si la API de GitHub responde 403 (límite) se usa la página web
try:
    import urllib.request as _ur, urllib.error as _ue
    _orig = _ur.urlopen
    def _fake(req, *a, **k):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "api.github.com" in url:
            raise _ue.HTTPError(url, 403, "rate limit", {}, None)
        return _orig(req, *a, **k)
    mm.urllib.request.urlopen = _fake
    got = []
    wk = mm.UpdateCheckWorker()
    wk.result.connect(got.append)
    wk.run()
    mm.urllib.request.urlopen = _orig
    print("actualizar con 403:", ascii(got[0] if got else None)[:300], flush=True)
    assert got and got[0].get("ok") and got[0].get("tag", "").startswith("v") and got[0].get("url", "").endswith(".zip")
except Exception:
    print("FALLO actualizar403", ascii(traceback.format_exc()), flush=True)

# ---------------- salida de audio: sigue al altavoz predeterminado y se puede elegir en el menú
try:
    from PyQt6.QtWidgets import QMenu as _QM
    outs = mm.QMediaDevices.audioOutputs()
    print("salida audio: dispositivos", [ascii(d.description()) for d in outs], "actual", ascii(w.audio.device().description()), flush=True)
    m_ = _QM()
    w.fill_out_menu(m_)
    print("salida audio: menú", [ascii(a.text()) for a in m_.actions() if a.text()], flush=True)
    w.follow_audio_output()
    assert m_.actions()
except Exception:
    print("FALLO salida", ascii(traceback.format_exc()), flush=True)

# ---------------- «Unir carpeta de artistas con la biblioteca por géneros»
try:
    import merge_folders, imageio_ffmpeg, subprocess as _sp
    ua = os.path.join(root, "Union", "Artistas")
    ug = os.path.join(root, "Union", "Generos")
    tiny = os.path.join(root, "Union", "t.mp3")
    os.makedirs(ua, exist_ok=True)
    _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", "-c:a", "libmp3lame",
             "-b:a", "64k", "-y", tiny], check=True)
    def put(*parts):
        d = os.path.join(*parts)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy(tiny, d)
    put(ua, "Bunbury", "01. Nueva.mp3"); put(ua, "Bunbury", "Album 1", "02. Del album.mp3")
    put(ua, "Café Tacvba", "03. Eres.mp3"); put(ua, "Nuevo Artista", "04. Algo.mp3"); put(ua, "Tungas", "05. Repetida.mp3")
    put(ua, "07. Bunbury - Suelta.mp3")                                  # suelta, sin etiquetas: artista por el nombre
    put(ua, "Tungas - Vamos Perdiendo (2014)", "01. Del disco.mp3")      # carpeta de álbum «Artista - Álbum»
    put(ug, "ROCK", "Español", "Rock Alternativo", "Bunbury", "10. Ya estaba.mp3")
    put(ug, "ROCK", "Español", "Rock Alternativo", "Bunbury", "Album 1", "11. Otra.mp3")
    put(ug, "ROCK", "Cafe Tacvba", "12. Vieja.mp3"); put(ug, "PUNK", "Tungas", "05. Repetida.mp3")
    os.remove(tiny)
    w.load_folder(ua)
    wait(500)
    w.open_merge_folders(ua)
    wait(500)
    dlg = w._tool
    dlg.dst_le.setText(ug)
    dlg.analyze()
    wait(300)
    shot(dlg, "s_unir_carpetas")
    rows = [(os.path.basename(a) if isinstance(a, str) else "suelta:" + a[1], dlg.choice(cb)[0]) for a, _n, cb in dlg.rows]
    print("unir filas:", ascii(rows), ascii(dlg.status.text()), flush=True)
    _q = merge_folders.QMessageBox.question
    _i = merge_folders.QMessageBox.information
    merge_folders.QMessageBox.question = staticmethod(lambda *a, **k: merge_folders.QMessageBox.StandardButton.Yes)
    merge_folders.QMessageBox.information = staticmethod(lambda *a, **k: None)
    dlg.run()
    merge_folders.QMessageBox.question, merge_folders.QMessageBox.information = _q, _i
    allf = sorted(os.path.relpath(os.path.join(d, f), os.path.join(root, "Union")) for d, _, fs in os.walk(os.path.join(root, "Union")) for f in fs)
    print("unir resultado:", ascii(allf), flush=True)
    bun = os.path.join("Generos", "ROCK", "Español", "Rock Alternativo", "Bunbury")
    assert os.path.join(bun, "01. Nueva.mp3") in allf and os.path.join(bun, "Album 1", "02. Del album.mp3") in allf
    assert os.path.join("Generos", "ROCK", "Cafe Tacvba", "03. Eres.mp3") in allf
    assert os.path.join("Artistas", "Nuevo Artista", "04. Algo.mp3") in allf
    assert os.path.join("Artistas", "Tungas", "05. Repetida.mp3") in allf
    assert os.path.join(bun, "07. Bunbury - Suelta.mp3") in allf
    assert os.path.join("Generos", "PUNK", "Tungas", "Tungas - Vamos Perdiendo (2014)", "01. Del disco.mp3") in allf
    assert not os.path.isdir(os.path.join(ua, "Bunbury"))
    dlg.close()
    w.undo_fs()
    wait(300)
    assert os.path.isfile(os.path.join(ua, "Bunbury", "Album 1", "02. Del album.mp3"))
    print("unir deshacer: ok", flush=True)
except Exception:
    print("FALLO unir", ascii(traceback.format_exc()), flush=True)

# ---------------- muchos archivos: renombrar y copiar en segundo plano, y el registro de bloqueos
try:
    import imageio_ffmpeg, subprocess as _sp
    big = os.path.join(root, "Muchos")
    os.makedirs(big, exist_ok=True)
    seed = os.path.join(big, "seed.mp3")
    _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", "-c:a", "libmp3lame",
             "-b:a", "64k", "-y", seed], check=True)
    srcs = []
    for i in range(40):
        d = os.path.join(big, f"{i + 1:02d}. Artista - Tema {i}.mp3")
        shutil.copy(seed, d)
        srcs.append(d)
    os.remove(seed)
    w.load_folder(big)
    wait(800)
    t0 = time.perf_counter()
    w.do_renames([(p, w.strip_numbering(os.path.splitext(os.path.basename(p))[0])) for p in srcs])
    names = sorted(os.listdir(big))
    print("muchos: renombrar 40 en", round(time.perf_counter() - t0, 2), "s ->", ascii(names[:2]), len(names), flush=True)
    assert len(names) == 40 and names[0].startswith("Artista - Tema")
    dst = os.path.join(root, "MuchosCopia")
    os.makedirs(dst, exist_ok=True)
    w.copy_items([os.path.join(big, n) for n in names], dst)
    print("muchos: copiados", len(os.listdir(dst)), flush=True)
    assert len(os.listdir(dst)) == 40
    w.undo_fs()
    wait(300)
    assert sorted(os.listdir(big))[0].startswith("01. ")
    hw = mm.HangWatch(QApplication.instance())
    bl = os.path.join(os.path.dirname(mm.error_log_path()), "bloqueos.txt")
    wait(1500)
    time.sleep(7.5)   # la ventana «congelada» 7.5 s
    wait(500)
    with open(bl, encoding="utf-8", errors="replace") as fh:
        txt = fh.read()
    print("bloqueos:", ascii(txt[-600:]), flush=True)
    assert "capturas.py" in txt and "Thread" in txt
    hw.t.stop()
    import faulthandler; faulthandler.cancel_dump_traceback_later()
except Exception:
    print("FALLO muchos", ascii(traceback.format_exc()), flush=True)
# ---------------- índice de la biblioteca y deshacer etiquetas guardadas
try:
    import libindex, tagundo, imageio_ffmpeg, subprocess as _sp, core as _cc
    ud = os.path.join(root, "Deshacer")
    os.makedirs(ud, exist_ok=True)
    img = QImage(300, 300, QImage.Format.Format_RGB32)
    img.fill(QColor("#c03030"))
    ba = QByteArray(); bf = QBuffer(ba); bf.open(QIODevice.OpenModeFlag.WriteOnly); img.save(bf, "JPG", 90)
    cover_red = bytes(ba)
    fmts = {"mp3": ["-c:a", "libmp3lame"], "flac": ["-c:a", "flac"], "m4a": ["-c:a", "aac"], "ogg": ["-c:a", "libvorbis"],
            "opus": ["-c:a", "libopus"]}
    files = []
    for ext, codec in fmts.items():
        fp = os.path.join(ud, f"Prueba {ext}.{ext}")
        _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2", *codec,
                 "-metadata", "title=Original", "-metadata", "genre=Rock", "-y", fp], check=True)
        mm.write_extra(fp, "letra vieja", cover_red)
        files.append(fp)
    before = {fp: (mm.read_tags(fp)["title"], mm.read_tags(fp)["genre"], bool(mm.inspect_file(fp).get("cover")),
                   mm.inspect_file(fp).get("lyrics")) for fp in files}
    print("deshacer antes:", ascii(before), flush=True)
    assert all(v[0] == "Original" and v[2] for v in before.values())
    w.load_folder(ud)
    wait(800)
    for fp in files:
        w.pending[fp] = {"title": "Cambiado", "genre": "", "_cover": b"", "lyrics": "letra nueva"}
    w.save_all()
    wait(800)
    mid = {fp: (mm.read_tags(fp)["title"], mm.read_tags(fp)["genre"], bool(mm.inspect_file(fp).get("cover")))
           for fp in files}
    print("deshacer tras guardar:", ascii(mid), flush=True)
    assert all(v[0] == "Cambiado" and not v[2] for v in mid.values())
    w.undo_fs()
    wait(800)
    after = {fp: (mm.read_tags(fp)["title"], mm.read_tags(fp)["genre"], bool(mm.inspect_file(fp).get("cover")),
                  mm.inspect_file(fp).get("lyrics")) for fp in files}
    print("deshacer después:", ascii(after), flush=True)
    for fp in files:
        assert after[fp][:3] == before[fp][:3], fp
        assert (after[fp][3] or "").strip() == (before[fp][3] or "").strip(), fp
    # el audio sigue sonando igual (duración intacta)
    print("deshacer duraciones:", [mm.tech_info(fp).get("dur") for fp in files], flush=True)
    # índice: segunda lectura sin abrir el archivo, y un archivo movido se reconoce
    libindex.flush()
    big = os.path.join(root, "MuchosCopia")
    many = [os.path.join(big, n) for n in sorted(os.listdir(big))]
    t0 = time.perf_counter(); [mm.read_tags(p) for p in many]; t1 = time.perf_counter()
    [mm.read_tags(p) for p in many]; t2 = time.perf_counter()
    print(f"indice: 1a lectura {t1 - t0:.3f}s, 2a {t2 - t1:.3f}s, en indice {libindex.count()}", flush=True)
    calls = []
    real = _cc.read_tags_file
    def spy(p):
        calls.append(p)
        return real(p)
    _cc.read_tags_file = spy
    longf = os.path.join(ud, "larga.flac")   # una canción de verdad pesa varios MB (las muy pequeñas no se reconocen al moverlas)
    _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=8", "-c:a", "flac",
             "-metadata", "title=Original", "-y", longf], check=True)
    mm.read_tags(longf)
    calls.clear()
    mv = os.path.join(ud, "Sub", "movida.flac")
    os.makedirs(os.path.dirname(mv), exist_ok=True)
    shutil.move(longf, mv)
    t = mm.read_tags(mv)
    print("indice movida:", ascii(t.get("title")), "lecturas:", len(calls), flush=True)
    assert t.get("title") == "Original" and not calls
    mm.write_tags(mv, {"title": "Tras mover"})
    print("indice tras guardar:", ascii(mm.read_tags(mv).get("title")), "lecturas:", len(calls), flush=True)
    assert mm.read_tags(mv).get("title") == "Tras mover" and len(calls) == 1
    _cc.read_tags_file = real
except Exception:
    print("FALLO deshacer/indice", ascii(traceback.format_exc()), flush=True)
# ---------------- estética 2.63
try:
    print("escala:", mm.screen_logical_height(), mm.ui_scale_factor(), mm.ui_scale_factor("1.3"), flush=True)
    ch = mm.ChipLabel(); ch.resize(70, 28); ch.set_full("🧩 MPEG-1 L3"); print("chip corto:", ascii(ch.text()), flush=True)
    ch.resize(300, 28); ch.set_full("🧩 MPEG-1 L3"); print("chip ancho:", ascii(ch.text()), flush=True)
    print("arbol: columna", w.tree.header().sectionSize(0), "visor", w.tree.viewport().width(), flush=True)
    print("fab:", w.pl_fab.isVisible(), "margen abajo:", w.rightlow_lay.contentsMargins().bottom(), flush=True)
except Exception:
    print("FALLO estetica", ascii(traceback.format_exc()), flush=True)
# ---------------- deshacer eliminar (sacar de la papelera)
try:
    dd = os.path.join(root, "Papelera")
    os.makedirs(os.path.join(dd, "Carpeta borrada"), exist_ok=True)
    src0 = os.path.join(root, "MuchosCopia", sorted(os.listdir(os.path.join(root, "MuchosCopia")))[0])
    f1 = os.path.join(dd, "Borrame.mp3"); shutil.copy(src0, f1)
    shutil.copy(src0, os.path.join(dd, "Carpeta borrada", "dentro.mp3"))
    w.load_folder(dd); wait(500)
    old_conf = cfg.value("confirm_delete", 1); cfg.setValue("confirm_delete", 0)
    w.delete_paths([f1, os.path.join(dd, "Carpeta borrada")])
    for _ in range(60):
        wait(200)
        if not w._deleting.isRunning():
            break
    wait(300)
    print("papelera: borrados", not os.path.exists(f1), not os.path.isdir(os.path.join(dd, "Carpeta borrada")),
          "pendiente:", len(getattr(w, "trash_undo", [])), flush=True)
    import trashundo
    print("papelera: encontrados", len(trashundo.find([f1, os.path.join(dd, "Carpeta borrada")])), flush=True)
    w.undo_fs(); wait(500)
    print("papelera: recuperados", os.path.exists(f1), os.path.exists(os.path.join(dd, "Carpeta borrada", "dentro.mp3")),
          ascii(w.statusBar().currentMessage()), flush=True)
    assert os.path.exists(f1) and os.path.exists(os.path.join(dd, "Carpeta borrada", "dentro.mp3"))
    cfg.setValue("confirm_delete", old_conf)
except Exception:
    print("FALLO papelera", ascii(traceback.format_exc()), flush=True)
# ---------------- redimensionar muchas portadas (en segundo plano)
try:
    rd = os.path.join(root, "Redimensionar")
    os.makedirs(rd, exist_ok=True)
    img = QImage(900, 900, QImage.Format.Format_RGB32); img.fill(QColor("#2060c0"))
    ba = QByteArray(); bf = QBuffer(ba); bf.open(QIODevice.OpenModeFlag.WriteOnly); img.save(bf, "JPG", 90)
    src0 = os.path.join(root, "MuchosCopia", sorted(os.listdir(os.path.join(root, "MuchosCopia")))[0])
    for i in range(14):
        fp = os.path.join(rd, f"Cancion {i:02d}.mp3"); shutil.copy(src0, fp); mm.write_extra(fp, None, bytes(ba))
    w.load_folder(rd); wait(600)
    w.list.selectAll(); wait(300); w.on_select(); wait(300)
    t0 = time.perf_counter()
    w.resize_covers(300)
    dims = {mm.cover_dims(w.pending[p]["_cover"]) for p in w.cur_paths if "_cover" in w.pending.get(p, {})}
    print(f"redimensionar: {len(w.cur_paths)} sel, pendientes {sum(1 for p in w.cur_paths if '_cover' in w.pending.get(p, {}))},"
          f" tamaños {dims}, {time.perf_counter() - t0:.2f}s", ascii(w.statusBar().currentMessage()), flush=True)
    assert dims == {(300, 300)}
    w.save_all(); wait(800)
    print("redimensionar guardado:", {mm.cover_dims(mm.inspect_file(p)["cover"]) for p in w.cur_paths}, flush=True)
except Exception:
    print("FALLO redimensionar", ascii(traceback.format_exc()), flush=True)
# ---------------- Ctrl+Z / Ctrl+Y (deshacer y rehacer)
try:
    from PyQt6.QtTest import QTest
    zd = os.path.join(root, "Rehacer"); os.makedirs(os.path.join(zd, "Destino"), exist_ok=True)
    src0 = os.path.join(root, "MuchosCopia", sorted(os.listdir(os.path.join(root, "MuchosCopia")))[0])
    a = os.path.join(zd, "Mover.mp3"); shutil.copy(src0, a)
    w.load_folder(zd); wait(500)
    w.move_items([a], os.path.join(zd, "Destino")); wait(300)
    b = os.path.join(zd, "Destino", "Mover.mp3")
    print("rehacer: movido", os.path.exists(b), "siguiente deshacer:", ascii(w.next_undo()), flush=True)
    w.list.setFocus(); QTest.keyClick(w.list, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier); wait(400)
    print("rehacer: tras Ctrl+Z", os.path.exists(a), "rehacer:", ascii(w.next_redo()), flush=True)
    assert os.path.exists(a) and w.next_redo()
    w.list.setFocus(); QTest.keyClick(w.list, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier); wait(400)
    print("rehacer: tras Ctrl+Y", os.path.exists(b), flush=True)
    assert os.path.exists(b)
    w.undo_fs(); wait(300); assert os.path.exists(a)
    # etiquetas: guardar, deshacer, rehacer
    w.load_folder(zd); wait(500)
    w.pending[a] = {"title": "Nuevo titulo"}; w.save_all(); wait(500)
    t1 = mm.read_tags(a)["title"]
    w.undo_fs(); wait(400); t2 = mm.read_tags(a)["title"]
    w.redo_fs(); wait(400); t3 = mm.read_tags(a)["title"]
    print("rehacer etiquetas:", ascii((t1, t2, t3)), flush=True)
    assert t1 == "Nuevo titulo" and t2 != "Nuevo titulo" and t3 == "Nuevo titulo"
    # un recuadro de texto con el foco: Ctrl+Z deshace lo escrito, no los archivos
    w.undo_fs(); wait(300)
    le = w.inputs["comment"]; le.setFocus(); le.setText(""); QTest.keyClicks(le, "hola"); wait(100)
    nr = w.next_redo()
    QTest.keyClick(le, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier); wait(300)
    print("rehacer recuadro:", ascii(le.text()), "rehacer intacto:", w.next_redo() == nr, flush=True)
    # menú del fondo
    m_items = []
    orig_exec = mm.TMenu.exec
    def fake_exec(self_, *a_):
        m_items.extend(x.text() for x in self_.actions())
    mm.TMenu.exec = fake_exec
    w.list_menu(QPoint(w.list.viewport().width() - 5, w.list.viewport().height() - 5))
    mm.TMenu.exec = orig_exec
    print("menu fondo:", ascii(m_items[:3]), flush=True)
    w.list.clearSelection(); wait(100); c0 = w.statusBar().currentMessage()
    w.list.selectAll(); wait(100); c1 = w.statusBar().currentMessage()
    w.statusBar().showMessage("9 archivo(s) guardado(s)."); wait(100); c2 = w.statusBar().currentMessage()
    w.statusBar().showMessage("dura poco", 300); wait(700); c3 = w.statusBar().currentMessage()
    print("conteo:", ascii((c0, c1, c2, c3)), flush=True)
    assert "seleccionad" in c1 and "seleccionad" in c2 and "guardado" in c2 and "seleccionad" in c3   # «1 de 1 seleccionada» (F1-07)
    shot(w, "18_conteo_seleccion")
except Exception:
    print("FALLO rehacer", ascii(traceback.format_exc()), flush=True)
# ---------------- W1: «Unir carpetas» no pisa canciones (Beatles / The Beatles, sueltas) y artistas no latinos
try:
    import merge_folders, folders_by, imageio_ffmpeg, subprocess as _sp
    _ff = imageio_ffmpeg.get_ffmpeg_exe()
    ub = os.path.join(root, "UnionW1")
    ua, ug = os.path.join(ub, "Artistas"), os.path.join(ub, "Generos")
    os.makedirs(ua, exist_ok=True)
    t1, t2 = os.path.join(ub, "t1.mp3"), os.path.join(ub, "t2.mp3")
    for t, d in ((t1, 1), (t2, 2)):   # dos audios distintos (1 s y 2 s) para saber cuál es cuál
        _sp.run([_ff, "-loglevel", "error", "-f", "lavfi", "-i", f"sine=d={d}", "-c:a", "libmp3lame", "-b:a", "64k",
                 "-y", t], check=True)
    def put(src, *parts):
        d = os.path.join(*parts)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy(src, d)
        return d
    put(t1, ua, "Beatles", "01.mp3"); put(t2, ua, "The Beatles", "01.mp3")      # mismo nombre, canciones distintas
    with open(os.path.join(ua, "Beatles", "01.lrc"), "w", encoding="utf-8") as fh:
        fh.write("[00:00.00]letra")
    put(t1, ua, "03. Beatles - Help.mp3")                                        # suelta del mismo artista
    put(t1, ua, "Кино", "Группа крови.mp3"); put(t2, ua, "宇多田ヒカル", "初恋.mp3"); put(t1, ua, "방탄소년단", "Dynamite.mp3")
    put(t1, ug, "ROCK", "Beatles", "10. Ya estaba.mp3")
    put(t1, ug, "ROCK", "Кино", "Старая.mp3"); put(t1, ug, "JPOP", "宇多田ヒカル", "Viejo.mp3")
    put(t1, ug, "KPOP", "방탄소년단", "Viejo.mp3")
    os.remove(t1); os.remove(t2)
    # tamaño de cada archivo en su sitio (los dos «01.mp3» son de 1 s y 2 s: así se sabe si alguno se pisó o se cambió)
    sizes_before = {os.path.relpath(os.path.join(d, f), ua): os.path.getsize(os.path.join(d, f))
                    for d, _, fs in os.walk(ua) for f in fs}
    assert merge_folders.norm("Кино") != merge_folders.norm("宇多田ヒカル") != merge_folders.norm("방탄소년단") != ""
    assert merge_folders.norm("Y&T") == "yt" and merge_folders.norm("The Beatles") == merge_folders.norm("Beatles")
    w.load_folder(ua); wait(500)
    w.open_merge_folders(ua); wait(500)
    dlg = w._tool
    dlg.dst_le.setText(ug)
    dlg.analyze(); wait(300)
    shot(dlg, "w1_unir_carpetas")
    rows = [(os.path.basename(a) if isinstance(a, str) else "suelta:" + a[1], dlg.choice(cb)) for a, _n, cb in dlg.rows]
    print("w1 unir filas:", ascii(rows), flush=True)
    tg = {r[0]: r[1][1] for r in rows}
    assert os.path.basename(tg["Кино"]) == "Кино" and os.path.basename(tg["宇多田ヒカル"]) == "宇多田ヒカル"
    assert os.path.basename(tg["방탄소년단"]) == "방탄소년단"
    _q, _i = merge_folders.QMessageBox.question, merge_folders.QMessageBox.information
    merge_folders.QMessageBox.question = staticmethod(lambda *a, **k: merge_folders.QMessageBox.StandardButton.Yes)
    merge_folders.QMessageBox.information = staticmethod(lambda *a, **k: None)
    try:
        dlg.run()
    finally:
        merge_folders.QMessageBox.question, merge_folders.QMessageBox.information = _q, _i
    allf = sorted(os.path.relpath(os.path.join(d, f), ub) for d, _, fs in os.walk(ub) for f in fs)
    print("w1 unir resultado:", ascii(allf), flush=True)
    bea = os.path.join("Generos", "ROCK", "Beatles")
    got = sorted(f for f in os.listdir(os.path.join(ub, bea)) if f.endswith(".mp3"))
    assert got == sorted(["01.mp3", "01 (2).mp3", "03. Beatles - Help.mp3", "10. Ya estaba.mp3"]), got
    # ninguna canción se perdió: los mismos tamaños de antes (uno de 1 s y otro de 2 s para los dos «01.mp3»)
    s01 = sorted(os.path.getsize(os.path.join(ub, bea, f)) for f in ("01.mp3", "01 (2).mp3"))
    assert s01[0] != s01[1], "los dos 01.mp3 deberían ser distintos"
    lrc_ok = [f for f in os.listdir(os.path.join(ub, bea)) if f.endswith(".lrc")]
    assert len(lrc_ok) == 1 and os.path.splitext(lrc_ok[0])[0] in ("01", "01 (2)"), lrc_ok
    assert os.path.join("Generos", "ROCK", "Кино", "Группа крови.mp3") in allf
    assert os.path.join("Generos", "JPOP", "宇多田ヒカル", "初恋.mp3") in allf
    assert os.path.join("Generos", "KPOP", "방탄소년단", "Dynamite.mp3") in allf
    dlg.close()
    w.undo_fs(); wait(500)
    sizes_after = {os.path.relpath(os.path.join(d, f), ua): os.path.getsize(os.path.join(d, f))
                   for d, _, fs in os.walk(ua) for f in fs}
    print("w1 unir deshacer:", sizes_before == sizes_after, flush=True)
    assert sizes_before == sizes_after, ascii((sizes_before, sizes_after))
    assert os.path.isfile(os.path.join(ua, "Beatles", "01.mp3")) and os.path.isfile(os.path.join(ua, "The Beatles", "01.mp3"))
    assert os.path.isfile(os.path.join(ua, "Кино", "Группа крови.mp3"))
    # safe_move nunca sobrescribe
    a1 = os.path.join(ub, "sm_a.txt"); b1 = os.path.join(ub, "sm_b.txt")
    open(a1, "w").write("nuevo"); open(b1, "w").write("viejo")
    r1 = folders_by.safe_move(a1, b1)
    assert open(b1).read() == "viejo" and open(r1).read() == "nuevo" and r1.endswith("sm_b (2).txt") and not os.path.exists(a1)
    assert folders_by.safe("Con") == "Con_" and folders_by.safe("aux.mp3") == "aux_.mp3" and folders_by.safe("Console") == "Console"
    print("w1 unir: ok", flush=True)
except Exception:
    print("FALLO w1 unir", ascii(traceback.format_exc()), flush=True)

# ---------------- W1: «Separar carpeta por artista» no pisa un archivo que aparece después de la vista previa; Ctrl+Z con .lrc
try:
    import folders_by, imageio_ffmpeg, subprocess as _sp
    _ff = imageio_ffmpeg.get_ffmpeg_exe()
    sp = os.path.join(root, "SepararW1")
    os.makedirs(sp, exist_ok=True)
    for name, art in (("01. Uno.mp3", "Soda Stereo"), ("02. Dos.mp3", "Кино")):
        _sp.run([_ff, "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", "-c:a", "libmp3lame", "-b:a", "64k",
                 "-metadata", "artist=" + art, "-y", os.path.join(sp, name)], check=True)
    with open(os.path.join(sp, "01. Uno.lrc"), "w", encoding="utf-8") as fh:
        fh.write("[00:00.00]letra")
    w.load_folder(sp); wait(500)
    w.open_split_artist(sp); wait(800)
    dlg = w._tool
    plan = [(os.path.basename(a), os.path.relpath(b, sp)) for a, b in dlg.plan]
    print("w1 separar plan:", ascii(plan), flush=True)
    # después de la vista previa aparece otro archivo con el mismo nombre en el destino (la ventana no es modal)
    intruso = os.path.join(sp, "Soda Stereo", "01. Uno.mp3")
    os.makedirs(os.path.dirname(intruso), exist_ok=True)
    with open(intruso, "wb") as fh:
        fh.write(b"NO TOCAR")
    _q = folders_by.QMessageBox.question
    folders_by.QMessageBox.question = staticmethod(lambda *a, **k: folders_by.QMessageBox.StandardButton.Yes)
    try:
        dlg.run()
        for _ in range(100):
            if dlg.worker is None:
                break
            wait(100)
    finally:
        folders_by.QMessageBox.question = _q
    now = sorted(os.path.relpath(os.path.join(d, f), sp) for d, _, fs in os.walk(sp) for f in fs)
    print("w1 separar resultado:", ascii(now), flush=True)
    assert open(intruso, "rb").read() == b"NO TOCAR"
    assert os.path.join("Soda Stereo", "01. Uno (2).mp3") in now and os.path.join("Soda Stereo", "01. Uno (2).lrc") in now
    assert os.path.join("Кино", "02. Dos.mp3") in now
    dlg.close()
    w.undo_fs(); wait(500)
    back = sorted(f for f in os.listdir(sp) if f.endswith((".mp3", ".lrc")))
    print("w1 separar deshacer:", ascii(back), flush=True)
    assert back == ["01. Uno.lrc", "01. Uno.mp3", "02. Dos.mp3"]
    assert open(intruso, "rb").read() == b"NO TOCAR"
    print("w1 separar: ok", flush=True)
except Exception:
    print("FALLO w1 separar", ascii(traceback.format_exc()), flush=True)

# ---------------- W1: «Géneros en lote»: álbumes en japonés / ruso no se juntan en uno
try:
    import genres
    tags = {"a": {"artist": "宇多田ヒカル", "album": "Fantôme"}, "b": {"artist": "宇多田ヒカル", "album": "初恋"},
            "c": {"artist": "宇多田ヒカル", "album": "ディープ・リバー"}, "d": {"artist": "Кино", "album": "Группа крови"},
            "e": {"artist": "Кино", "album": "Звезда по имени Солнце"}, "f": {"artist": "Кино", "album": "Группа крови"}}
    sw = genres.ScanWorker(list(tags), lambda p: tags[p], True)
    res = []
    sw.done.connect(lambda g: res.append(g))
    sw.run()   # directo, en este hilo
    keys = sorted(g["key"] for g in res[0])
    print("w1 generos claves:", ascii(keys), flush=True)
    assert len(keys) == 5 and not any(k.endswith("|") for k in keys)
    assert genres.norm("Électro (Deluxe)") == "electro" and not genres.is_generic("ロック") and genres.is_generic("Rock")
    # sin artista: clave «?|…» (no «|…»); y la caché vieja con claves vacías «artista|» o «|álbum» se olvida
    sw2 = genres.ScanWorker(["x"], lambda p: {"artist": "", "album": "Greatest Hits"}, True)
    res2 = []
    sw2.done.connect(lambda g: res2.append(g))
    sw2.run()
    assert [g["key"] for g in res2[0]] == ["?|greatest hits"], ascii(res2)
    _cp = genres.cache_path
    _tmpc = os.path.join(root, "w1_cache_generos.json")
    with open(_tmpc, "w", encoding="utf-8") as fh:
        json.dump({"宇多田ヒカル|": {"genre": "J-Pop"}, "|greatest hits": {"genre": "Rock"},
                   "soda stereo|signos": {"genre": "Rock"}, "song|C:/a.mp3": {"genre": "Pop"}, "mal": "x"}, fh)
    genres.cache_path = lambda: _tmpc
    try:
        assert sorted(genres.load_cache()) == ["soda stereo|signos", "song|C:/a.mp3"], ascii(genres.load_cache())
    finally:
        genres.cache_path = _cp
    print("w1 generos: ok", flush=True)
except Exception:
    print("FALLO w1 generos", ascii(traceback.format_exc()), flush=True)

# ---------------- W1: safe_move en Windows de verdad: archivo en uso, otra unidad (D:), fecha conservada
try:
    import folders_by
    sm = os.path.join(root, "SafeMoveW1")
    os.makedirs(os.path.join(sm, "b"), exist_ok=True)
    def _mk(p, txt, mt=None):
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(txt)
        if mt:
            os.utime(p, (mt, mt))
        return p
    # 1) misma unidad, destino ocupado: «(2)», el viejo intacto, la fecha se conserva
    a = _mk(os.path.join(sm, "s.mp3"), "nuevo", 1000000000)
    _mk(os.path.join(sm, "b", "s.mp3"), "viejo")
    r = folders_by.safe_move(a, os.path.join(sm, "b", "s.mp3"))
    assert os.path.basename(r) == "s (2).mp3" and not os.path.exists(a), r
    assert open(os.path.join(sm, "b", "s.mp3")).read() == "viejo" and open(r).read() == "nuevo"
    assert int(os.path.getmtime(r)) == 1000000000
    # 2) archivo abierto (en uso): no se mueve, se avisa con error, no queda ninguna copia
    a = _mk(os.path.join(sm, "u.mp3"), "u")
    fh_busy = open(a, "rb")
    try:
        try:
            folders_by.safe_move(a, os.path.join(sm, "b", "u.mp3"))
            moved_busy = True
        except OSError:
            moved_busy = False
    finally:
        fh_busy.close()
    print("w1 safe_move en uso: movido =", moved_busy, flush=True)
    if not moved_busy:
        assert os.path.exists(a) and not os.path.exists(os.path.join(sm, "b", "u.mp3"))
    # 3) otra unidad (en GitHub hay C: y D:): copia exclusiva + borrar; si está en uso no queda duplicado
    other = None
    for drv in ("D:\\", "E:\\", "C:\\"):
        if os.path.isdir(drv) and os.path.splitdrive(drv)[0].upper() != os.path.splitdrive(root)[0].upper():
            other = drv
            break
    if other:
        od = os.path.join(other, "MusicManagerPruebaW1")
        os.makedirs(od, exist_ok=True)
        try:
            a = _mk(os.path.join(sm, "t.mp3"), "t", 1000000000)
            _mk(os.path.join(od, "t.mp3"), "viejoD")
            r = folders_by.safe_move(a, os.path.join(od, "t.mp3"))
            assert os.path.basename(r) == "t (2).mp3" and not os.path.exists(a) and open(r).read() == "t", r
            assert open(os.path.join(od, "t.mp3")).read() == "viejoD" and int(os.path.getmtime(r)) == 1000000000
            a = _mk(os.path.join(sm, "v.mp3"), "v")
            fh_busy = open(a, "rb")
            try:
                try:
                    folders_by.safe_move(a, os.path.join(od, "v.mp3"))
                    moved_busy = True
                except OSError:
                    moved_busy = False
            finally:
                fh_busy.close()
            print("w1 safe_move otra unidad en uso: movido =", moved_busy, flush=True)
            if not moved_busy:
                assert os.path.exists(a) and not os.path.exists(os.path.join(od, "v.mp3"))
        finally:
            shutil.rmtree(od, ignore_errors=True)
    print("w1 safe_move: ok", "(con otra unidad)" if other else "(sin otra unidad)", flush=True)
except Exception:
    print("FALLO w1 safe_move", ascii(traceback.format_exc()), flush=True)

# ---------------- W2: búsqueda + selección (C1), «‹varios valores›» (C2), pendientes entre selecciones (C6), escribir
# mientras se recarga la lista (C9), portada que no se puede leer (C14), mejorar con IA (NUEVO-1/C12), pegar portada (C4)
try:
    from PyQt6.QtTest import QTest
    import covercrop as _cc_w2
    fd = os.path.join(root, "FiltroW2")
    shutil.rmtree(fd, ignore_errors=True)
    os.makedirs(fd, exist_ok=True)
    src0 = os.path.join(root, "MuchosCopia", sorted(os.listdir(os.path.join(root, "MuchosCopia")))[0])
    fl = []
    for i in range(20):
        fp = os.path.join(fd, f"Tema {i:02d}.mp3")
        shutil.copy(src0, fp)
        mm.write_tags(fp, {"title": f"Titulo {i}", "artist": "The Beatles" if i % 5 == 0 else f"Otro {i}",
                           "genre": "Pop", "album": f"Album {i % 3}"})
        fl.append(fp)
    w.pending.clear(); w.edited.clear(); w.lyrics_edited = False; w.mark_items()   # que no salga «¿Guardar?»
    w.chk_sub.blockSignals(True); w.chk_sub.setChecked(False); w.chk_sub.blockSignals(False)
    w.search.clear()
    w.load_folder(fd); wait(1200)
    for fp in fl:
        w.tags_of(fp)   # que la búsqueda ya conozca las etiquetas
    def visibles():
        return [w.list.item(r).data(mm.PATH_ROLE) for r in range(w.list.count())
                if w.list.item(r).data(mm.KIND_ROLE) != "dir"]

    # --- C1: Ctrl+A (20) → buscar «beatles» (4) → Ctrl+A → género «Rock»: solo cambian las 4 que se ven
    w.list.setFocus()
    QTest.keyClick(w.list, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier); wait(400); w.on_select()
    assert len(w.cur_paths) == 20, len(w.cur_paths)
    w.search.setText("beatles"); wait(900)
    vis = visibles()
    print("W2 C1: visibles", len(vis), "cur_paths", len(w.cur_paths), "actual:", ascii(os.path.basename(w.current_path() or "")),
          flush=True)
    assert len(vis) == 4 and set(w.cur_paths) == set(vis), (len(vis), len(w.cur_paths))
    assert w.current_path() in vis
    w.list.setFocus()
    QTest.keyClick(w.list, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier); wait(400); w.on_select()
    le = w.inputs["genre"]; le.setFocus(); le.selectAll(); QTest.keyClicks(le, "Rock"); wait(100)
    w.apply_form()
    rock = {p for p, ch in w.pending.items() if ch.get("genre") == "Rock"}
    print("W2 C1: pendientes con Rock", len(rock), flush=True)
    assert rock == set(vis)
    w.search.clear(); wait(600)
    assert set(w.cur_paths) == set(vis), len(w.cur_paths)   # sin búsqueda siguen solo las que se veían
    w.save_all(); wait(800)
    genres = {fp: mm.read_tags(fp)["genre"] for fp in fl}
    print("W2 C1: géneros guardados", sorted(set(genres.values())), sum(1 for g in genres.values() if g == "Rock"), flush=True)
    assert all(genres[fp] == ("Rock" if fp in vis else "Pop") for fp in fl)

    # --- C2: tres canciones con títulos distintos: escribir una letra y borrarla NO borra los títulos
    w.load_folder(fd); wait(500)
    w.list.clearSelection()
    rows = [r for r in range(w.list.count()) if w.list.item(r).data(mm.KIND_ROLE) != "dir"][:3]
    for r in rows:
        w.list.item(r).setSelected(True)
    wait(400); w.on_select()
    three = list(w.cur_paths)
    le = w.inputs["title"]
    print("W2 C2: texto", ascii(le.text()), "aviso", ascii(le.placeholderText()), "varios:", "title" in w._multi_keys,
          "botón ✕:", w._clear_acts["title"].isVisible(), flush=True)
    assert le.text() == "" and "title" in w._multi_keys and w._clear_acts["title"].isVisible()
    assert not w._clear_acts["date"].isVisible()   # el año es igual (vacío) en las 3: sin ✕
    le.setFocus(); QTest.keyClicks(le, "x"); QTest.keyClick(le, Qt.Key.Key_Backspace); wait(100)
    assert "title" in w.edited
    w.apply_form()
    assert not any("title" in w.pending.get(p, {}) for p in three), w.pending
    # escribir un valor común, aplicarlo y luego dejar el campo en blanco: el campo vuelve a mostrar lo pendiente
    le.setFocus(); QTest.keyClicks(le, "Comun"); wait(100); w.apply_form()
    le.selectAll(); QTest.keyClick(le, Qt.Key.Key_Delete); wait(100); w.apply_form()
    print("W2 C2: tras borrar lo aplicado", ascii(le.text()), flush=True)
    assert le.text() == "Comun" and all(w.pending[p]["title"] == "Comun" for p in three)
    w.pending.clear(); w.mark_items(); w.on_select()
    w.save_all(); wait(600)
    titles = [mm.read_tags(p)["title"] for p in three]
    print("W2 C2: títulos tras guardar", ascii(titles), flush=True)
    assert all(t.startswith("Titulo ") for t in titles)
    # vaciar a propósito con el ✕ (se confirma con Sí)
    import edit_mixin as _em_w2
    _qmb = _em_w2.QMessageBox
    class _SiaTodo:
        StandardButton = _qmb.StandardButton
        @staticmethod
        def question(*a, **k):
            return _qmb.StandardButton.Yes
    try:
        _em_w2.QMessageBox = _SiaTodo
        w.clear_field_all("comment")
    finally:
        _em_w2.QMessageBox = _qmb
    assert all(w.pending.get(p, {}).get("comment") == "" for p in three)
    w.pending.clear(); w.mark_items(); w.on_select()

    # --- C6: los cambios pendientes sobreviven al cambiar de selección (sin preguntar «¿Desea guardar?»)
    asked = []
    w.yes_no_save = lambda *a: asked.append(1) or False
    try:
        a_, b_, c_ = rows[0], rows[1], rows[2]
        w.list.clearSelection(); w.list.item(a_).setSelected(True); w.list.setCurrentRow(a_); wait(400); w.on_select()
        pa = w.cur_paths[0]
        le = w.inputs["title"]; le.setFocus(); le.selectAll(); QTest.keyClicks(le, "Nuevo W2"); wait(100)
        w.list.setFocus(); w.list.setCurrentRow(b_); wait(500)
        w.list.setCurrentRow(c_); wait(500)
        print("W2 C6: preguntas", len(asked), "pendiente A:", ascii(w.pending.get(pa)), ascii(w.pend_lbl.text()), flush=True)
        assert not asked and w.pending.get(pa, {}).get("title") == "Nuevo W2"
        w.save_all(); wait(600)
        assert mm.read_tags(pa)["title"] == "Nuevo W2"
        # --- C9: la lista se recarga sola (misma selección) mientras escribes: el texto y el cursor no cambian
        le = w.inputs["comment"]; le.setFocus(); le.selectAll(); QTest.keyClicks(le, "Hola "); wait(100)
        w.load_folder(fd, select=w.selected_paths() or None); wait(300)
        print("W2 C9:", ascii(le.text()), le.cursorPosition(), "editando:", "comment" in w.edited, flush=True)
        assert le.text() == "Hola " and le.cursorPosition() == 5 and "comment" in w.edited
        QTest.keyClicks(le, "mundo"); wait(100)
        assert le.text() == "Hola mundo"
        w.edited.clear(); w.pending.clear(); w.mark_items(); w.on_select()
    finally:
        del w.yes_no_save

    # --- C14: portada que no se puede leer: no abre la ventana de recorte (antes ZeroDivisionError)
    opened = []
    _crop = _cc_w2.CropDialog
    _cc_w2.CropDialog = lambda *a, **k: opened.append(1) or _crop(*a, **k)
    try:
        w.list.clearSelection(); w.list.item(rows[0]).setSelected(True); wait(300); w.on_select()
        w.pending.setdefault(w.cur_paths[0], {})["_cover"] = b"esto no es una imagen"
        w.resize_covers(300)
        print("W2 C14: recortes abiertos", len(opened), ascii(w.statusBar().currentMessage()), flush=True)
        assert not opened
        v_ = _cc_w2.CropView(QImage()); v_.resize(200, 200); print("W2 C14 geo:", v_.geo(), flush=True)
    finally:
        _cc_w2.CropDialog = _crop
        w.pending.clear(); w.mark_items()

    # --- NUEVO-1 / C12: «Mejorar con IA» con varias de álbumes distintos: casilla desmarcada y va a la canción actual
    img = QImage(300, 300, QImage.Format.Format_RGB32); img.fill(QColor("#30a050"))
    ba = QByteArray(); bf = QBuffer(ba); bf.open(QIODevice.OpenModeFlag.WriteOnly); img.save(bf, "JPG", 90)
    w.list.clearSelection()
    for r in rows:
        w.list.item(r).setSelected(True)
        w.pending.setdefault(w.list.item(r).data(mm.PATH_ROLE), {})["_cover"] = bytes(ba)
    w.list.setCurrentRow(rows[1], mm.QItemSelectionModel.SelectionFlag.NoUpdate); wait(300); w.on_select()
    cur = w.current_path()
    w.open_upscale(); wait(300)
    dlg = w._upscale
    print("W2 upscale: primera", ascii(os.path.basename(dlg.paths[0])), "actual", ascii(os.path.basename(cur)),
          "casilla", dlg.all_sel.isChecked(), flush=True)
    assert dlg.paths[0] == cur and not dlg.all_sel.isChecked()
    big = QImage(600, 600, QImage.Format.Format_RGB32); big.fill(QColor("#a03030"))
    dlg.result = big
    dlg.apply(); wait(200)
    got = [p for p in w.cur_paths if mm.cover_dims(w.pending[p]["_cover"]) == (600, 600)]
    print("W2 upscale: con portada nueva", [ascii(os.path.basename(p)) for p in got], flush=True)
    assert got == [cur]
    w.pending.clear(); w.mark_items()

    # --- C4: copiar portada aquí, luego copiar OTRA imagen del mismo tamaño: se pega la otra, no la vieja
    w.list.clearSelection(); w.list.item(rows[0]).setSelected(True); wait(300); w.on_select()
    w.pending.setdefault(w.cur_paths[0], {})["_cover"] = bytes(ba)
    w.copy_cover()
    other = QImage(300, 300, QImage.Format.Format_RGB32); other.fill(QColor("#ffd000"))
    QApplication.clipboard().setImage(other); wait(200)
    w.list.clearSelection(); w.list.item(rows[1]).setSelected(True); wait(300); w.on_select()
    w.paste_cover()
    pasted = QImage.fromData(w.pending[w.cur_paths[0]]["_cover"])
    px = QColor(pasted.pixel(150, 150))
    print("W2 C4: color pegado", px.name(), flush=True)
    assert abs(px.red() - 0xff) < 30 and abs(px.green() - 0xd0) < 30   # amarillo (la otra), no verde (la vieja)
    w.pending.clear(); w.mark_items(); w.on_select()
    # --- C1 al cambiar de carpeta: el editor no se queda con canciones de la carpeta anterior
    w.list.selectAll(); wait(400); w.on_select()
    w.load_folder(os.path.join(root, "MuchosCopia")); wait(600)
    lst_ = set(visibles())
    print("W2 C1 carpeta nueva: cur_paths", len(w.cur_paths), "fuera de la lista", len(set(w.cur_paths) - lst_), flush=True)
    assert set(w.cur_paths) <= lst_
    print("W2 ok", flush=True)
except Exception:
    print("FALLO W2", ascii(traceback.format_exc()), flush=True)

# ---------------- W4: quitar numeración (strip_numbering) sin comerse «50 Cent», «3 Doors Down»…
try:
    casos = [("8. Canción", None, "Canción"), ("8.1 Canción", None, "Canción"), ("08 - Canción", None, "Canción"),
             ("2-09. Bunbury - X", None, "Bunbury - X"),
             ("03 Grupo Néctar - El Arbolito", None, "Grupo Néctar - El Arbolito"),
             ("09. 3BallMTY, Morenito - Tu Carita", None, "3BallMTY, Morenito - Tu Carita"),
             ("09. 50 Cent - In Da Club", None, "50 Cent - In Da Club"),
             ("7 Rings", None, "7 Rings"), ("9-1-1", None, "9-1-1"), ("3-2-1 Go", None, "3-2-1 Go"),
             ("50 Cent - In Da Club", None, "50 Cent - In Da Club"),
             ("3 Doors Down - Kryptonite", None, "3 Doors Down - Kryptonite"),
             ("10 Years - Wasteland", None, "10 Years - Wasteland"),
             ("3 Doors Down - Kryptonite", "5/12", "3 Doors Down - Kryptonite"),
             ("3 Doors Down - Kryptonite", "3/12", "Doors Down - Kryptonite"),   # la pista 3 coincide: sí era numeración
             ("8 Canción", "8", "Canción"), ("7 Rings", "3", "7 Rings"), ("99 Luftballons", None, "99 Luftballons"),
             ("311 - Amber", None, "311 - Amber"), ("112 - Peaches & Cream", "4", "112 - Peaches & Cream"),
             ("311 - Amber", "11", "Amber"), ("100. Canción", None, "Canción")]
    malos = [(t, tr_, w.strip_numbering(t, tr_), esp) for t, tr_, esp in casos if w.strip_numbering(t, tr_) != esp]
    print("W4 numeracion: fallos", ascii(malos), flush=True)
    assert not malos
except Exception:
    print("FALLO W4 numeracion", ascii(traceback.format_exc()), flush=True)
# ---------------- W4: renombrar carpeta solo cambiando mayúsculas (abba -> ABBA) y pendientes que siguen a la carpeta
try:
    rc = os.path.join(root, "W4Renombrar")
    os.makedirs(os.path.join(rc, "abba"), exist_ok=True)
    src0 = os.path.join(root, "MuchosCopia", sorted(os.listdir(os.path.join(root, "MuchosCopia")))[0])
    s1 = os.path.join(rc, "abba", "Waterloo.mp3"); shutil.copy(src0, s1)
    w.load_folder(os.path.join(rc, "abba")); wait(500)
    w.pending[os.path.normpath(s1)] = {"title": "Pendiente W4"}
    w.do_rename_folder(os.path.join(rc, "abba"), "ABBA"); wait(500)
    print("W4 mayusculas:", ascii(os.listdir(rc)), ascii(w.current_dir), flush=True)
    assert "ABBA" in os.listdir(rc) and "abba" not in os.listdir(rc)
    n1 = os.path.join(rc, "ABBA", "Waterloo.mp3")
    print("W4 pendientes tras renombrar:", ascii([k for k in w.pending if "Waterloo" in k]), flush=True)
    assert w.pending.get(os.path.normpath(n1), {}).get("title") == "Pendiente W4"
    # otro nombre (no solo mayúsculas) y vuelta atrás con Ctrl+Z / Ctrl+Y
    w.do_rename_folder(os.path.join(rc, "ABBA"), "ABBA Gold"); wait(400)
    n2 = os.path.normpath(os.path.join(rc, "ABBA Gold", "Waterloo.mp3"))
    assert os.path.exists(n2) and w.pending.get(n2, {}).get("title") == "Pendiente W4"
    w.undo_fs(); wait(400)
    print("W4 deshacer renombrar:", ascii(os.listdir(rc)), ascii(w.current_dir), flush=True)
    assert os.path.isdir(os.path.join(rc, "ABBA")) and w.pending.get(os.path.normpath(n1), {}).get("title") == "Pendiente W4"
    w.undo_fs(); wait(400)   # ABBA -> abba (deshacer solo mayúsculas)
    print("W4 deshacer mayusculas:", ascii(os.listdir(rc)), flush=True)
    assert "abba" in os.listdir(rc)
    w.redo_fs(); wait(400)
    print("W4 rehacer mayusculas:", ascii(os.listdir(rc)), flush=True)
    assert "ABBA" in os.listdir(rc)
    w.pending.pop(os.path.normpath(n1), None)
    for k in [k for k in w.pending if "Waterloo" in k]:
        w.pending.pop(k, None)
except Exception:
    print("FALLO W4 mayusculas", ascii(traceback.format_exc()), flush=True)
# ---------------- W4: Supr en la lista sin nada seleccionado NO borra la carpeta abierta en el árbol
try:
    from PyQt6.QtTest import QTest
    src0 = os.path.join(root, "MuchosCopia", sorted(os.listdir(os.path.join(root, "MuchosCopia")))[0])
    nd = os.path.join(root, "W4NoBorrar"); os.makedirs(nd, exist_ok=True)
    shutil.copy(src0, os.path.join(nd, "Queda.mp3"))
    w.refresh_trees(); wait(300)
    w.tree.reveal(nd); wait(200)
    w.load_folder(nd); wait(500)
    old_conf = cfg.value("confirm_delete", 1); cfg.setValue("confirm_delete", 0)
    w.list.clearSelection(); w.list.setFocus(); wait(200)
    print("W4 sin seleccion: arbol", ascii(w.tree.selected_dirs()), "lista", ascii(w.selected_all_paths()), flush=True)
    w.delete_current(); wait(300)
    QTest.keyClick(w.list, Qt.Key.Key_Delete); wait(300)
    for _ in range(20):
        wait(100)
        if getattr(w, "_deleting", None) is None or not w._deleting.isRunning():
            break
    print("W4 sin seleccion: carpeta sigue", os.path.isdir(nd), os.path.exists(os.path.join(nd, "Queda.mp3")), flush=True)
    assert os.path.isdir(nd) and os.path.exists(os.path.join(nd, "Queda.mp3"))
    cfg.setValue("confirm_delete", old_conf)
except Exception:
    print("FALLO W4 sin seleccion", ascii(traceback.format_exc()), flush=True)
# ---------------- W4: ¿la unidad tiene papelera? (USB / red = no: se avisa y no se ofrece Ctrl+Z)
try:
    import files_mixin
    print("W4 papelera: C:", files_mixin.has_recycle_bin(os.path.join(root, "x.mp3")),
          "UNC:", files_mixin.has_recycle_bin(r"\\servidor\musica\x.mp3"), flush=True)
    assert files_mixin.has_recycle_bin(r"\\servidor\musica\x.mp3") is False
    # disco fijo (aunque nunca se haya borrado nada en él y no exista todavía «$Recycle.Bin»): sí hay papelera
    assert files_mixin.has_recycle_bin(os.path.join(root, "x.mp3")) is True
    assert files_mixin.has_recycle_bin(r"\\?\UNC\servidor\musica\x.mp3") is False
except Exception:
    print("FALLO W4 papelera", ascii(traceback.format_exc()), flush=True)
# ---------------- W4: mover carpeta sin anidar «Nombre/Nombre» y deshacer 12+ con barra de progreso
try:
    import files_mixin
    src0 = os.path.join(root, "MuchosCopia", sorted(os.listdir(os.path.join(root, "MuchosCopia")))[0])
    md = os.path.join(root, "W4Mover"); os.makedirs(os.path.join(md, "Destino"), exist_ok=True)
    files = []
    for i in range(14):
        fp = os.path.join(md, f"Cancion {i:02d}.mp3"); shutil.copy(src0, fp); files.append(fp)
    w.load_folder(md); wait(400)
    w.move_items(files, os.path.join(md, "Destino")); wait(500)
    assert all(os.path.exists(os.path.join(md, "Destino", os.path.basename(f))) for f in files)
    w.undo_fs(); wait(600)
    print("W4 deshacer 14:", sum(os.path.exists(f) for f in files), ascii(w.statusBar().currentMessage()), flush=True)
    assert all(os.path.exists(f) for f in files)
    # safe_move nunca mete una carpeta dentro de otra que ya existe
    os.makedirs(os.path.join(md, "Album", "x"), exist_ok=True); os.makedirs(os.path.join(md, "Destino", "Album"), exist_ok=True)
    try:
        files_mixin.safe_move(os.path.join(md, "Album"), os.path.join(md, "Destino", "Album"))
        raise AssertionError("safe_move debía negarse")
    except FileExistsError:
        pass
    assert not os.path.exists(os.path.join(md, "Destino", "Album", "Album"))
except Exception:
    print("FALLO W4 mover", ascii(traceback.format_exc()), flush=True)
# ---------------- W4: cerrar una ventana con un hilo trabajando no cierra el programa de golpe
try:
    import gc, widgets as _wg
    from PyQt6.QtCore import QThread, pyqtSignal
    from PyQt6.QtWidgets import QDialog

    class _Lento(QThread):
        hecho = pyqtSignal(str)

        def run(self):
            time.sleep(1.0)
            self.hecho.emit("listo")

    dlg_ = QDialog(w); dlg_.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dlg_.worker = _wg.keep_thread_alive(_Lento()); dlg_.worker.hecho.connect(dlg_.setWindowTitle); dlg_.worker.start()
    dlg_.show(); wait(100)
    _wg.detach_thread(dlg_.worker, dlg_.worker.hecho)
    dlg_.close(); dlg_ = None; gc.collect(); wait(2500)
    print("W4 hilos vivos tras cerrar:", len(_wg._LIVE_THREADS), flush=True)
    assert len(_wg._LIVE_THREADS) == 0
except Exception:
    print("FALLO W4 hilos", ascii(traceback.format_exc()), flush=True)

# ---------------- canciones repetidas: no agrupar versiones distintas y marcar solo copias reales (W5: E1, N1)
try:
    import dupes, imageio_ffmpeg, subprocess as _sp
    from mutagen.easyid3 import EasyID3 as _E3
    rp = os.path.join(root, "Repetidas")
    shutil.rmtree(rp, ignore_errors=True)
    os.makedirs(os.path.join(rp, "Disco A"), exist_ok=True)
    os.makedirs(os.path.join(rp, "Disco B"), exist_ok=True)
    os.makedirs(os.path.join(rp, "Volumen normalizado"), exist_ok=True)

    def mk(rel, secs, kbps, artist=None, title=None, codec="libmp3lame"):
        fp = os.path.join(rp, rel)
        _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", f"sine=d={secs}",
                 "-c:a", codec] + (["-b:a", f"{kbps}k"] if codec == "libmp3lame" else []) + ["-y", fp], check=True)
        if artist is not None or title is not None:
            t = _E3()
            if artist is not None:
                t["artist"] = artist
            if title is not None:
                t["title"] = title
            t.save(fp)
        return fp
    # clave de título: lo que es la misma canción se agrupa; lo que es otra versión, no
    for a, b in [("Song", "Song (Remastered 2011)"), ("Song", "Song - Remastered"), ("Song", "Song (feat. X)"),
                 ("Song", "Song [Official Video]"), ("Don't Stop", "Dont Stop"), ("Canción", "cancion")]:
        assert dupes._norm(a) == dupes._norm(b), (a, b)
    for a, b in [("Canción", "Canción (En Vivo)"), ("Song (Part 1)", "Song (Part 2)"), ("東京", "大阪"),
                 ("Song (Marshmello Remix)", "Song (Alan Walker Remix)"), ("Video Games", "Games")]:
        assert dupes._norm(a) != dupes._norm(b), (a, b)
    mk("Song Part 1.mp3", 3, 128, "Grupo", "Song (Part 1)")
    mk("Song Part 2.mp3", 3, 128, "Grupo", "Song (Part 2)")
    mk("Alone MM.mp3", 3, 128, "Alone", "Alone (Marshmello Remix)")
    mk("Alone AW.mp3", 3, 128, "Alone", "Alone (Alan Walker Remix)")
    mk("Live W.mp3", 3, 128, "Grupo", "Show (Live at Wembley)")
    mk("Live T.mp3", 3, 128, "Grupo", "Show (Live in Tokyo)")
    mk("Tokio.mp3", 3, 128, "Grupo", "東京 2")
    mk("Osaka.mp3", 3, 128, "Grupo", "大阪 2")
    mk(os.path.join("Disco A", "01.mp3"), 3, 128)            # sin etiquetas: no se agrupan
    mk(os.path.join("Disco B", "01.mp3"), 3, 128)
    mk(os.path.join("Disco A", "Intro.mp3"), 2, 128)        # sin etiquetas y distinta duración: no se agrupan
    mk(os.path.join("Disco B", "Intro.mp3"), 6, 128)
    best = mk("Real.mp3", 4, 192, "Grupo", "Real")           # copia real: igual artista, título y duración
    worse = mk("Real (copia).mp3", 4, 64, "Grupo", "Real (Remastered 2011)")
    mk("Larga 1.mp3", 3, 192, "Grupo", "Larga")              # mismo título, duración muy distinta: se agrupan sin marcar
    mk("Larga 2.mp3", 9, 128, "Grupo", "Larga")
    # copia de «Normalizar volumen» en FLAC (mejor «calidad» que el original): no se debe ver ni preferir
    norm_copy = mk(os.path.join("Volumen normalizado", "Real.flac"), 4, 0, codec="flac")   # sin ID3: etiquetas FLAC
    from mutagen.flac import FLAC as _FL
    _f = _FL(norm_copy); _f["artist"] = "Grupo"; _f["title"] = "Real"; _f.save()
    w.load_folder(rp); wait(400)

    def scan_groups(include_derived):
        dlg = dupes.DupesDialog(rp, mm.AUDIO_EXT, w, send2trash=None)
        dlg.scope.setCurrentIndex(1)
        dlg.mode.setCurrentIndex(0)
        dlg.derived.setChecked(include_derived)
        dlg.show(); wait(200)
        dlg.start()
        for _ in range(100):
            wait(100)
            if dlg.worker is not None and not dlg.worker.isRunning() and dlg.go.isEnabled():
                break
        wait(300)
        res = []
        for i in range(dlg.tree.topLevelItemCount()):
            top = dlg.tree.topLevelItem(i)
            res.append([(top.child(j).data(0, Qt.ItemDataRole.UserRole),
                         top.child(j).checkState(0) == Qt.CheckState.Checked) for j in range(top.childCount())])
        return dlg, res
    dlg, groups = scan_groups(False)
    shot(dlg, "repetidas_w5")
    names = [sorted(os.path.basename(p) for p, _c in g) for g in groups]
    print("repetidas W5: grupos", ascii(names), flush=True)
    print("repetidas W5: marcadas", ascii([os.path.relpath(p, rp) for g in groups for p, c in g if c]),
          ascii(dlg.status.text()), flush=True)
    assert sorted(names) == sorted([["Larga 1.mp3", "Larga 2.mp3"], ["Real (copia).mp3", "Real.mp3"]]), names
    marked = [p for g in groups for p, c in g if c]
    assert [os.path.normcase(p) for p in marked] == [os.path.normcase(worse)], marked   # solo la copia real
    dlg.close(); wait(200)
    # incluyendo las copias normalizadas: el original nunca se marca, la copia FLAC no se prefiere
    dlg, groups = scan_groups(True)
    real = [g for g in groups if any(os.path.basename(p) == "Real.mp3" for p, _c in g)][0]
    print("repetidas W5 (con normalizadas):", ascii([(os.path.relpath(p, rp), c) for p, c in real]), flush=True)
    assert os.path.normcase(real[0][0]) == os.path.normcase(best) and not real[0][1], real
    assert not any(c for p, c in real if os.path.normcase(p) == os.path.normcase(best))
    dlg.close(); wait(200)
except Exception:
    print("FALLO repetidas W5", ascii(traceback.format_exc()), flush=True)
# ---------------- YouTube: no reemplazar una canción con el mismo nombre (W5: E2)
try:
    import ytdl, types as _types
    # descarga completa con un yt-dlp falso (sin internet): la canción vieja no se toca y no quedan restos
    yd2 = os.path.join(root, "DescargaYT2")
    shutil.rmtree(yd2, ignore_errors=True); os.makedirs(yd2)
    with open(os.path.join(yd2, "Tema.mp3"), "wb") as fh:
        fh.write(b"VIEJA")

    class _FakeYDL:
        fail = False

        def __init__(self, o):
            self.o = o

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def download(self, urls):
            d = os.path.dirname(self.o["outtmpl"])
            for n in ("Tema.webm", "Tema.webm.part"):
                with open(os.path.join(d, n), "wb") as fh:
                    fh.write(b"x")
            if _FakeYDL.fail:
                raise RuntimeError("video no disponible")
            with open(os.path.join(d, "Tema.mp3"), "wb") as fh:
                fh.write(b"NUEVA")
    _real_yt = sys.modules.get("yt_dlp")
    sys.modules["yt_dlp"] = _types.SimpleNamespace(YoutubeDL=_FakeYDL)
    try:
        res = {}
        dw = ytdl.DlWorker("https://example.com/v", yd2, 192)
        dw.done.connect(lambda f: res.setdefault("done", f))
        dw.fail.connect(lambda m: res.setdefault("fail", m))
        dw.run()                       # se llama directo (sin hilo) para probar la lógica
        _FakeYDL.fail = True
        dw2 = ytdl.DlWorker("https://example.com/v", yd2, 192)
        dw2.fail.connect(lambda m: res.setdefault("fail", m))
        dw2.run()
    finally:
        if _real_yt is not None:
            sys.modules["yt_dlp"] = _real_yt
        else:
            sys.modules.pop("yt_dlp", None)
    print("ytdl W5 (descarga):", ascii(res), ascii(sorted(os.listdir(yd2))), flush=True)
    assert open(os.path.join(yd2, "Tema.mp3"), "rb").read() == b"VIEJA"
    assert [os.path.basename(x) for x in res.get("done", [])] == ["Tema (2).mp3"], res
    assert "fail" in res
    assert sorted(os.listdir(yd2)) == ["Tema (2).mp3", "Tema.mp3"], os.listdir(yd2)   # sin .webm, .part ni temporal
    # limpieza de temporales viejas: solo las que tienen la señal del programa
    viejo = os.path.join(yd2, ytdl.TMP_PREFIX + "viejo"); os.makedirs(viejo)
    open(os.path.join(viejo, ytdl.TMP_MARK), "w").close()
    ajena = os.path.join(yd2, ytdl.TMP_PREFIX + "ajena"); os.makedirs(ajena)
    open(os.path.join(ajena, "mia.mp3"), "w").close()
    _t = time.time() - 8 * 3600
    for _p in (viejo, ajena):
        os.utime(_p, (_t, _t))
    ytdl.clean_old_tmp(yd2)
    assert not os.path.exists(viejo) and os.path.exists(os.path.join(ajena, "mia.mp3"))
    shutil.rmtree(ajena)
    yd = os.path.join(root, "DescargaYT")
    shutil.rmtree(yd, ignore_errors=True); os.makedirs(yd)
    with open(os.path.join(yd, "Cancion.mp3"), "wb") as fh:
        fh.write(b"VIEJA")
    tmpd = os.path.join(yd, ytdl.TMP_PREFIX + "prueba"); os.makedirs(tmpd)
    with open(os.path.join(tmpd, "Cancion.mp3"), "wb") as fh:
        fh.write(b"NUEVA")
    dst = ytdl.move_new(os.path.join(tmpd, "Cancion.mp3"), ytdl.free_name(os.path.join(yd, "Cancion.mp3")))
    shutil.rmtree(tmpd)
    print("ytdl W5:", ascii(sorted(os.listdir(yd))), ascii(os.path.basename(dst)), flush=True)
    assert open(os.path.join(yd, "Cancion.mp3"), "rb").read() == b"VIEJA"
    assert os.path.basename(dst) == "Cancion (2).mp3" and open(dst, "rb").read() == b"NUEVA"
except Exception:
    print("FALLO ytdl W5", ascii(traceback.format_exc()), flush=True)
# ---------------- Navidrome: token cifrado y aviso http (W5: E5) · MusicBrainz: comillas (E13)
try:
    import navidrome, picard_tools, secret as _sec
    ini = os.path.join(root, "navi_prueba.ini")
    if os.path.exists(ini):
        os.remove(ini)
    ncfg = QSettings(ini, QSettings.Format.IniFormat)
    ncfg.setValue("navi_url", "http://192.168.1.10:4533"); ncfg.setValue("navi_user", "u")
    ncfg.setValue("navi_token", "abcdef0123"); ncfg.setValue("navi_salt", "sal1")   # como lo guardaba la 2.68
    navidrome.migrate_secrets(ncfg)
    raw = str(ncfg.value("navi_token")), str(ncfg.value("navi_salt"))
    print("navidrome W5: guardado", ascii(raw[0][:10]), "creds", ascii(navidrome.creds(ncfg)), flush=True)
    assert raw[0].startswith(_sec.PREFIX) and raw[1].startswith(_sec.PREFIX)
    assert navidrome.creds(ncfg)[2:] == ("abcdef0123", "sal1")
    assert not navidrome.http_warning("http://192.168.1.10:4533") and not navidrome.http_warning("http://localhost:4533")
    assert navidrome.http_warning("http://musica.example.com") and not navidrome.http_warning("https://musica.example.com")
    assert picard_tools.mb_quote('A "B" \\ C') == '"A \\"B\\" \\\\ C"'
except Exception:
    print("FALLO navidrome W5", ascii(traceback.format_exc()), flush=True)
# ---------------- Emparejar álbum: el último pedido gana, sin hilos destruidos (W5: E4)
try:
    import picard_tools
    _two = [os.path.join(first, f) for f in sorted(os.listdir(first)) if f.lower().endswith(".mp3")][:2]
    amd = picard_tools.AlbumMatchDialog(w, _two, mm.tech_info)
    got = []
    amd.run("release", lambda: (time.sleep(0.6), "A")[1], lambda r, e: got.append(("rel", r)))
    amd.run("release", lambda: "B", lambda r, e: got.append(("rel", r)))
    amd.run("release", lambda: "C", lambda r, e: got.append(("rel", r)))
    amd.run("cover", lambda: "COV", lambda r, e: got.append(("cov", r)))
    for _ in range(60):
        wait(100)
        if len(got) >= 2 and not amd._queue and not (amd.worker and amd.worker.isRunning()):
            break
    wait(300)
    print("emparejar W5:", ascii(got), flush=True)
    assert sorted(got) == [("cov", "COV"), ("rel", "C")], got
    amd.close(); wait(200)
except Exception:
    print("FALLO emparejar W5", ascii(traceback.format_exc()), flush=True)

# ---------------- W7: reproductor (siguiente/anterior, archivos borrados, soltar al guardar, atajos globales)
try:
    from PyQt6.QtTest import QTest
    import ctypes
    w7 = os.path.join(root, "W7Origen")
    w7b = os.path.join(root, "W7Otra")
    os.makedirs(w7, exist_ok=True)
    os.makedirs(w7b, exist_ok=True)
    src0 = os.path.join(w7b, "_base.mp3")   # 30 s de audio: no termina sola durante la prueba
    subprocess.run([ff, "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=30",
                    "-c:a", "libmp3lame", "-b:a", "64k", "-y", src0], check=True)
    for i in range(6):
        shutil.copy(src0, os.path.join(w7, f"{i:02d}. Origen {i}.mp3"))
    for i in range(3):
        shutil.copy(src0, os.path.join(w7b, f"{i:02d}. Otra {i}.mp3"))
    os.remove(src0)
    orig = sorted(os.path.join(w7, f) for f in os.listdir(w7))
    w.refresh_trees()
    w.load_folder(w7); wait(800)

    # 1) siguiente / anterior tras cambiar de carpeta: sigue en la carpeta de origen (D2)
    w.play_item(w.list.item(w.row_index[orig[1]]), user=False); wait(600)
    w.load_folder(w7b); wait(800)            # la usuaria se pone a mirar otra carpeta
    w.step_play(1); wait(600)
    print("W7 siguiente tras cambiar de carpeta:", ascii(os.path.basename(w.playing_path)), flush=True)
    assert w.playing_path == orig[2], w.playing_path
    w.player.setPosition(0); wait(100)
    w.step_play(-1); wait(600)
    assert w.playing_path == orig[1], w.playing_path
    # «Anterior» con la canción empezada (> 3 s) vuelve al principio de la misma
    w.player.pause(); w.player.setPosition(3500); wait(400)
    w.step_play(-1); wait(400)
    print("W7 anterior con >3 s:", ascii(os.path.basename(w.playing_path)), w.player.position(), flush=True)
    assert w.playing_path == orig[1] and w.player.position() < 3000

    # 2) archivo borrado en la cola: se salta (D3)
    os.remove(orig[2])
    w.step_play(1); wait(600)
    print("W7 salta el borrado:", ascii(os.path.basename(w.playing_path)), flush=True)
    assert w.playing_path == orig[3], w.playing_path
    # archivo dañado (no es audio): al fallar pasa solo a la siguiente
    bad = orig[4]
    with open(bad, "wb") as fh:
        fh.write(b"esto no es audio" * 200)
    w.play_file(bad); wait(2500)
    print("W7 archivo dañado -> pasa a:", ascii(os.path.basename(w.playing_path or "")), flush=True)
    assert w.playing_path == orig[5], w.playing_path

    # 3) soltar la que suena para modificarla y reanudar en el mismo punto (D5)
    w.play_file(orig[3]); wait(800)
    w.player.setPosition(2000); wait(300)
    st = w.pause_for_file([orig[3]])
    assert st and st["playing"] and w.playing_path == orig[3]
    from mutagen.easyid3 import EasyID3 as _E3
    t = _E3(orig[3]); t["title"] = "Titulo W7 nuevo"; t.save()      # el archivo está libre: se puede escribir
    newp = os.path.join(w7, "03. Renombrada W7.mp3")
    os.rename(orig[3], newp)
    w.resume_after_file(st, {orig[3]: newp}); wait(1200)
    print("W7 reanuda tras soltar:", ascii(os.path.basename(w.playing_path)), w.player.position(),
          w.player.playbackState(), ascii(w.now_lbl.toolTip()), flush=True)
    assert w.playing_path == newp and w.player.position() >= 1500
    assert w.player.playbackState() == mm.QMediaPlayer.PlaybackState.PlayingState
    assert w.now_lbl.property("no_i18n") is True
    # REQUIERE LA CONEXIÓN de files_mixin.release_if / edit_mixin._save_all (ver INFORME de W7): guardar etiquetas
    # de la que suena NO la detiene ni la manda al principio
    if "keep" in w.release_if.__func__.__code__.co_varnames:
        w.load_folder(w7); wait(800)
        w.player.setPosition(2000); wait(300)
        w.pending.setdefault(newp, {})["comment"] = "guardado W7"
        w.save_all(); wait(1500)
        print("W7 guardar la que suena:", ascii(os.path.basename(w.playing_path or "")), w.player.position(),
              w.player.playbackState(), flush=True)
        assert w.playing_path == newp and w.player.position() >= 1500
        assert w.player.playbackState() == mm.QMediaPlayer.PlaybackState.PlayingState
    else:
        print("W7 guardar la que suena: (sin conectar todavía, se omite)", flush=True)

    # 4) atajos: AvPág/RePág/Pausa NO se reservan en Windows y la lectura directa no actúa con el programa delante
    w.activateWindow(); w.raise_(); wait(1200)    # refresh_global se aplica 0,5 s después
    print("W7 reservados en Windows:", sorted(w.music_keys.registered), "leídos:", sorted(w.music_keys.watch),
          "sondeo:", w.music_keys.poll.isActive(), flush=True)
    assert "hk_next" not in w.music_keys.registered and "hk_prev" not in w.music_keys.registered
    assert w.music_keys.poll.isActive()
    assert w.music_keys.poll_allowed() is False      # delante está nuestra propia ventana
    w.search.setFocus(); wait(200)
    before = w.playing_path
    ctypes.windll.user32.keybd_event(0x22, 0, 0, 0); wait(150)
    ctypes.windll.user32.keybd_event(0x22, 0, 2, 0); wait(1000)
    print("W7 AvPág escribiendo en el programa no cambia:", w.playing_path == before, flush=True)
    assert w.playing_path == before
    # (supervisión) datos reales de la ventana de delante: nuestro proceso, nombre del .exe legible
    import hotkeys as _hk
    fg = _hk._foreground_window()
    print("W7 ventana delante:", fg, flush=True)
    assert fg is not None
    if fg["pid"] != os.getpid():
        print("W7 (aviso) delante no está nuestra ventana; se omite la simulación de juego", flush=True)
    # (supervisión) simular «un juego delante» (como League of Legends): nuestro .exe pasa a la lista de juegos y
    # deja de contar como propio → la lectura directa SÍ actúa, una sola vez por pulsación, aunque se escriba
    mk = w.music_keys
    old_pid, old_games = mk.own_pid, set(mk.game_exes)
    try:
        if fg["pid"] != os.getpid() or not fg["exe"]:
            raise StopIteration
        mk.own_pid = -1
        mk.game_exes.add(fg["exe"].lower())
        assert mk.poll_allowed() is True
        g0 = w.playing_path
        ctypes.windll.user32.keybd_event(0x22, 0, 0, 0); wait(150)
        ctypes.windll.user32.keybd_event(0x22, 0, 2, 0); wait(1200)
        g1 = w.playing_path
        print("W7 simulando juego: AvPág cambia la canción:", ascii(os.path.basename(g0 or "")), "->",
              ascii(os.path.basename(g1 or "")), flush=True)
        assert g1 and g1 != g0
    except StopIteration:
        pass
    finally:
        mk.own_pid, mk.game_exes = old_pid, old_games
    # sin música: AvPág en la lista desplaza la lista y NO empieza a reproducir
    w.stop_play(); wait(800)
    w.list.setFocus()
    QTest.keyClick(w.list, Qt.Key.Key_PageDown); wait(600)
    print("W7 sin música AvPág no reproduce:", w.player.playbackState(), flush=True)
    assert w.player.playbackState() == mm.QMediaPlayer.PlaybackState.StoppedState

    # 5) biblioteca del reproductor: olvidar etiquetas guardadas (D10)
    inner = getattr(getattr(w, "mobile", None), "inner", None)
    if inner is not None:
        inner.lib.tags[newp] = ("viejo", "", "", "")
        w.lib_forget_tags([newp])
        assert newp not in inner.lib.tags
        print("W7 biblioteca olvida etiquetas: OK", flush=True)

    # 6) ventana de efectos: Esc para la muestra y borra el WAV temporal (D9)
    w.play_file(newp); wait(800)
    import fx as _fx
    dlg = _fx.FxDialog(newp, w, release=w.fx_release)
    dlg.show(); wait(300)
    dlg.preview()
    for _ in range(60):
        wait(200)
        if not dlg.busy():
            break
    wait(500)
    tmpw = dlg.tmp
    paused = w.player.playbackState() == mm.QMediaPlayer.PlaybackState.PausedState
    QTest.keyClick(dlg, Qt.Key.Key_Escape); wait(800)
    print("W7 efectos Esc: tmp", ascii(tmpw), "borrado:", not (tmpw and os.path.exists(tmpw)),
          "principal estaba en pausa:", paused, "ahora:", w.player.playbackState(), flush=True)
    assert not (tmpw and os.path.exists(tmpw))
    if paused:
        assert w.player.playbackState() == mm.QMediaPlayer.PlaybackState.PlayingState
    w.stop_play(); wait(300)
except Exception:
    print("FALLO W7 reproductor", ascii(traceback.format_exc()), flush=True)

# ---------------- W3: etiquetas MP3 v2.3 sin perder marcos, portadas delanteras/traseras, comentarios iTunes
try:
    import imageio_ffmpeg, subprocess as _sp, core as _cc, thumbs
    from mutagen.id3 import ID3 as _ID3, TYER as _TYER, TDAT as _TDAT, TIT2 as _TIT2, TSOP as _TSOP, TSOA as _TSOA, \
        TMOO as _TMOO, RVA2 as _RVA2, COMM as _COMM, APIC as _APIC, TXXX as _TXXX
    w3d = os.path.join(root, "W3 etiquetas")
    os.makedirs(w3d, exist_ok=True)

    def _w3_jpg(color, side=300, fmt="JPG"):
        im = QImage(side, side, QImage.Format.Format_RGB32); im.fill(QColor(color))
        ba = QByteArray(); bf = QBuffer(ba); bf.open(QIODevice.OpenModeFlag.WriteOnly); im.save(bf, fmt, 90)
        return bytes(ba)
    FRONT, BACK, NEW = _w3_jpg("#c03030"), _w3_jpg("#30c030"), _w3_jpg("#3030c0")

    def _w3_mp3(name):
        fp = os.path.join(w3d, name)
        _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "libmp3lame",
                 "-y", fp], check=True)
        w3t = _ID3()
        w3t.add(_TIT2(encoding=1, text="Original")); w3t.add(_TYER(encoding=1, text="1999")); w3t.add(_TDAT(encoding=1, text="2605"))
        w3t.add(_TSOP(encoding=1, text="Beatles, The")); w3t.add(_TSOA(encoding=1, text="Abbey Road")); w3t.add(_TMOO(encoding=1, text="Feliz"))
        w3t.add(_RVA2(desc="track", channel=1, gain=-3.5, peak=0.9)); w3t.add(_TXXX(encoding=1, desc="MI_DATO", text="42"))
        w3t.add(_COMM(encoding=1, lang="eng", desc="iTunSMPB", text=" 00000000 00000210 000007E0"))
        w3t.add(_COMM(encoding=1, lang="eng", desc="iTunNORM", text=" 00000300 00000300"))
        w3t.add(_COMM(encoding=1, lang="spa", desc="", text="mi comentario"))
        w3t.add(_APIC(encoding=1, mime="image/jpeg", type=3, desc="Cover", data=FRONT))
        w3t.add(_APIC(encoding=1, mime="image/jpeg", type=4, desc="Back", data=BACK))
        w3t.save(fp, v2_version=3)   # como lo dejan iTunes / Mp3tag (v2.3 con TSOP, TSOA…)
        return fp

    def _w3_check(fp, title, label, front=FRONT):
        w3raw = _ID3(fp, translate=False)   # tal cual está en el archivo, sin convertir
        keys = {k.split(":")[0] for k in w3raw.keys()}
        print(f"W3 {label}: v2.{w3raw.version[1]}", sorted(keys), flush=True)
        assert w3raw.version[1] == 3, (label, w3raw.version)
        assert "TDRC" not in keys and str(w3raw["TYER"]) == "1999", (label, keys)
        assert str(w3raw["TIT2"]) == title, (label, str(w3raw["TIT2"]))
        for k in ("TSOP", "TSOA", "TMOO", "RVA2", "TXXX"):
            assert k in keys, (label, k)
        descs = {w3c.desc for w3c in w3raw.getall("COMM")}
        assert {"iTunSMPB", "iTunNORM"} <= descs, (label, descs)
        pics = {w3a.type: w3a.data for w3a in w3raw.getall("APIC")}
        assert pics.get(4) == BACK, (label, "contraportada perdida")
        if front is not None:
            assert pics.get(3) == front, (label, "portada")
            assert mm.inspect_file(fp)["cover"] == front, (label, "inspect_file no da la delantera")

    # 1) write_tags (camino «easy»)
    w3a = _w3_mp3("W3 a.mp3")
    mm.write_tags(w3a, {"title": "Nuevo"})
    _w3_check(w3a, "Nuevo", "write_tags")
    assert mm.read_tags(w3a)["comment"] == "mi comentario", ascii(mm.read_tags(w3a))
    # comentario: cambiar y borrar sin tocar iTunSMPB / iTunNORM
    mm.write_tags(w3a, {"comment": "otro"})
    w3c = _ID3(w3a)
    assert [x.text[0] for x in w3c.getall("COMM") if not x.desc] == ["otro"] and w3c.getall("COMM:iTunSMPB:eng")
    mm.write_tags(w3a, {"comment": ""})
    w3c = _ID3(w3a)
    assert not [x for x in w3c.getall("COMM") if not x.desc] and w3c.getall("COMM:iTunSMPB:eng") and w3c.getall("COMM:iTunNORM:eng")
    print("W3 comentarios OK", flush=True)
    # v2.4 con año-mes (sin día) y músicos (TMCL): al guardar en v2.3 no se pierde el mes ni el instrumento
    from mutagen.id3 import TDRC as _TDRC, TMCL as _TMCL
    from mutagen.mp3 import EasyMP3 as _EMP3
    w3v4 = os.path.join(w3d, "W3 v24.mp3"); shutil.copy(w3a, w3v4)
    w3t = _ID3(w3v4); w3t.delall("TYER"); w3t.add(_TDRC(encoding=3, text="1999-03"))
    w3t.add(_TMCL(encoding=3, people=[["guitarra", "Pepe"]])); w3t.save(w3v4, v2_version=4)
    mm.write_tags(w3v4, {"title": "v24"})
    w3e = _EMP3(w3v4)
    print("W3 v2.4 -> v2.3:", _ID3(w3v4).version, w3e.get("date"), ascii(w3e.get("performer:guitarra")), flush=True)
    assert _ID3(w3v4).version[1] == 3 and w3e["date"] == ["1999-03"] and w3e["performer:guitarra"] == ["Pepe"]
    # 2) write_extra (letra + portada): cambia solo la delantera
    w3b = _w3_mp3("W3 b.mp3")
    mm.write_extra(w3b, "letra", NEW)
    _w3_check(w3b, "Original", "write_extra", front=NEW)
    mm.write_extra(w3b, None, b"")   # quitar portada: solo la delantera
    _w3_check(w3b, "Original", "quitar portada", front=None)
    assert 3 not in {x.type for x in _ID3(w3b).getall("APIC")}
    assert not mm.inspect_file(w3b).get("cover"), "tras quitar la portada no debe verse la contraportada como portada"
    # 3) guardar desde la ventana y deshacer con Ctrl+Z (tagundo.restore)
    w3cfile = _w3_mp3("W3 c.mp3")
    w.load_folder(w3d); wait(600)
    w.pending[w3cfile] = {"title": "Desde la ventana", "date": "2005", "_cover": NEW}
    w.save_all(); wait(600)
    w3raw = _ID3(w3cfile, translate=False)
    print("W3 ventana:", ascii(str(w3raw["TIT2"])), str(w3raw.get("TYER")), sorted({k.split(":")[0] for k in w3raw.keys()}), flush=True)
    assert str(w3raw["TYER"]) == "2005" and "TDRC" not in w3raw and "TSOP" in w3raw
    assert {x.type: x.data for x in w3raw.getall("APIC")} == {3: NEW, 4: BACK}
    w.undo_fs(); wait(600)
    _w3_check(w3cfile, "Original", "deshacer")
except Exception:
    print("FALLO W3 mp3", ascii(traceback.format_exc()), flush=True)
# ---------------- W3: portadas delantera + trasera en FLAC, M4A y OGG; portada WebP/BMP
try:
    import base64 as _b64
    from mutagen.flac import FLAC as _FLAC, Picture as _Pic
    from mutagen.mp4 import MP4 as _MP4, MP4Cover as _MP4Cover
    import mutagen as _mg

    def _w3_audio(name, codec):
        fp = os.path.join(w3d, name)
        _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2", *codec,
                 "-metadata", "title=Original", "-y", fp], check=True)
        return fp

    def _w3_pic(w3t, data):
        p = _Pic(); p.type, p.mime, p.data, p.width, p.height, p.depth = w3t, "image/jpeg", data, 300, 300, 24
        return p
    w3fl = _w3_audio("W3.flac", ["-c:a", "flac"])
    w3f = _FLAC(w3fl); w3f.add_picture(_w3_pic(3, FRONT)); w3f.add_picture(_w3_pic(4, BACK)); w3f.save()
    mm.write_extra(w3fl, None, NEW)
    w3got = {p.type: p.data for p in _FLAC(w3fl).pictures}
    print("W3 flac:", sorted(w3got), flush=True)
    assert w3got == {3: NEW, 4: BACK} and mm.inspect_file(w3fl)["cover"] == NEW
    mm.write_extra(w3fl, None, b"")
    assert {p.type for p in _FLAC(w3fl).pictures} == {4}
    w3m4 = _w3_audio("W3.m4a", ["-c:a", "aac"])
    w3f = _MP4(w3m4); w3f.tags["covr"] = [_MP4Cover(FRONT), _MP4Cover(BACK)]; w3f.save()
    mm.write_extra(w3m4, None, NEW)
    w3got = [bytes(x) for x in _MP4(w3m4).tags["covr"]]
    print("W3 m4a: imagenes", len(w3got), flush=True)
    assert w3got == [NEW, BACK]
    w3og = _w3_audio("W3.ogg", ["-c:a", "libvorbis"])
    w3f = _mg.File(w3og)
    w3f.tags["metadata_block_picture"] = [_b64.b64encode(_w3_pic(4, BACK).write()).decode(),
                                        _b64.b64encode(_w3_pic(3, FRONT).write()).decode()]
    w3f.save()
    assert mm.inspect_file(w3og)["cover"] == FRONT   # la delantera aunque no sea la primera
    mm.write_extra(w3og, None, NEW)
    w3got = {p.type: p.data for p in (_Pic(_b64.b64decode(x)) for x in _mg.File(w3og).tags["metadata_block_picture"])}
    assert w3got == {3: NEW, 4: BACK}, sorted(w3got)
    # portada BMP (y WebP si Qt la sabe escribir): se incrusta como JPEG de verdad
    w3bmp = _w3_jpg("#a0a020", 200, "BMP")
    assert mm.mime_of(w3bmp) == "image/bmp"
    w3pc = mm.prepare_cover(w3bmp, 1200)
    assert mm.mime_of(w3pc) == "image/jpeg", mm.mime_of(w3pc)
    mm.write_extra(w3fl, None, w3bmp)
    w3fr = [p for p in _FLAC(w3fl).pictures if p.type == 3][0]
    print("W3 bmp incrustada como:", w3fr.mime, w3fr.data[:3] == b"\xff\xd8\xff", flush=True)
    assert w3fr.mime == "image/jpeg" and w3fr.data[:3] == b"\xff\xd8\xff"
    w3webp = _w3_jpg("#20a0a0", 200, "WEBP")
    if w3webp:
        assert mm.mime_of(w3webp) == "image/webp" and mm.mime_of(mm.prepare_cover(w3webp, None)) in ("image/jpeg", "image/png")
        print("W3 webp OK", flush=True)
except Exception:
    print("FALLO W3 portadas", ascii(traceback.format_exc()), flush=True)
# ---------------- W3: nombres reservados, lecturas fallidas y caché, índice, deshacer, papelera, carpeta
try:
    from mutagen.flac import FLAC as _FLAC
    assert mm.safe_filename("CON") == "CON_" and mm.safe_filename("nul.mp3") == "nul_.mp3"
    assert mm.safe_filename("Com1.txt") == "Com1_.txt" and mm.safe_filename("Coney Island.mp3") == "Coney Island.mp3"
    assert mm.safe_filename("a" * 179 + " bcd") == "a" * 179   # recortado a 180 sin espacio final
    w3bad = os.path.join(w3d, "danada.mp3")
    with open(w3bad, "wb") as fh:
        fh.write(b"esto no es audio" * 10)
    w3t, w3ok = mm.read_tags_ok(w3bad)
    print("W3 lectura fallida:", w3ok, getattr(mm.read_tags(w3bad), "read_failed", False), flush=True)
    assert not w3ok and isinstance(mm.read_tags(w3bad), dict)
    w3tw = thumbs.ThumbWorker(64, mm.inspect_file, mm.read_tags, mm.find_folder_image)   # sin arrancar el hilo
    w3img, w3lyr, w3tg, w3ok = w3tw.build(w3bad)
    assert w3ok is False and w3tg == {}
    w3img, w3lyr, w3tg, w3ok = w3tw.build(w3a)
    assert w3ok is True and w3tg.get("title") == "Nuevo"
    # índice: una copia con la misma fecha y tamaño NO toma las etiquetas del original
    import libindex
    big1 = os.path.join(w3d, "grande1.flac")
    _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=8", "-c:a", "flac",
             "-metadata", "title=Uno", "-y", big1], check=True)
    mm.read_tags(big1)
    big2 = os.path.join(w3d, "grande2.flac")
    shutil.copy2(big1, big2)
    w3f = _FLAC(big2); w3f["title"] = "Dos"; w3f.save()
    w3st = os.stat(big1); os.utime(big2, ns=(w3st.st_atime_ns, w3st.st_mtime_ns))
    if os.path.getsize(big1) == os.path.getsize(big2):
        print("W3 indice copia:", ascii(mm.read_tags(big2).get("title")), flush=True)
        assert mm.read_tags(big2).get("title") == "Dos"
    # índice dañado: se cierra, se aparta y se crea otro
    libindex.flush()
    w3dbp = libindex.db_path()
    with libindex._lock:
        if libindex._db is not None:
            libindex._db.close()
        libindex._db = None
        for ext in ("-wal", "-shm"):
            try:
                os.remove(w3dbp + ext)
            except OSError:
                pass
        with open(w3dbp, "wb") as fh:
            fh.write(b"basura" * 2000)
    w3n = libindex.count()
    print("W3 indice dañado: nuevo", libindex._db is not None, "apartado", os.path.exists(w3dbp + ".danado"), w3n, flush=True)
    assert libindex._db is not None and os.path.exists(w3dbp + ".danado")
    # deshacer: si no se pudo copiar, se avisa y no se descarta el grupo
    import tagundo
    w3g = tagundo.begin("prueba W3")
    assert w3g.add(os.path.join(w3d, "no existe.mp3")) is False and w3g.failed == 1
    tagundo.discard_if_empty(w3g)
    assert tagundo._groups and tagundo._groups[-1] is w3g
    w3okn, w3errs = tagundo.undo_group(tagundo.pop(), _cc._save)
    print("W3 deshacer sin copia:", w3okn, ascii(w3errs), flush=True)
    assert w3okn == 0 and len(w3errs) == 1
    # papelera: el parámetro del momento del borrado
    import trashundo
    assert trashundo.find([os.path.join(w3d, "nunca borrado.mp3")], deleted_at=time.time()) == {}
    # imagen de carpeta: se ve al momento, sin vaciar nada a mano
    w3fd = os.path.join(w3d, "Carpeta imagen"); os.makedirs(w3fd, exist_ok=True)
    assert mm.find_folder_image(w3fd) is None
    wait(50)
    with open(os.path.join(w3fd, "folder.jpg"), "wb") as fh:
        fh.write(FRONT)
    print("W3 imagen de carpeta:", ascii(mm.find_folder_image(w3fd)), flush=True)
    assert mm.find_folder_image(w3fd) and mm.find_folder_image(w3fd).lower().endswith("folder.jpg")
except Exception:
    print("FALLO W3 varios", ascii(traceback.format_exc()), flush=True)
# ---------------- W3: reparar recortes sin perder calidad (ALAC sigue ALAC) y sin perder etiquetas
try:
    from mutagen.mp4 import MP4 as _MP4, MP4Cover as _MP4Cover
    import repair
    w3al = os.path.join(w3d, "W3 alac.m4a")
    _sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "alac",
             "-sample_fmt", "s32p", "-y", w3al], check=True)
    w3f = _MP4(w3al); w3f.tags["\xa9nam"] = ["Sin perdida"]; w3f.tags["soar"] = ["Beatles, The"]
    w3f.tags["covr"] = [_MP4Cover(FRONT), _MP4Cover(BACK)]; w3f.save()
    assert "alac" in repair.codec_args(w3al) and not repair.is_lossy(w3al)
    assert repair.build_cmd(os.path.join(w3d, "video.mp4"), os.path.join(w3d, "video.mp4")) is None
    w3out = os.path.join(w3d, "W3 alac (reparada).m4a")
    w3rw = repair.RepairWorker([(w3al, w3out, False)])
    w3res = []
    w3rw.step.connect(lambda i, o, e: w3res.append((o, e)))
    w3rw.run()   # en este mismo hilo
    wait(200)
    w3g = _MP4(w3out)
    print("W3 reparar:", ascii(w3res), w3g.info.codec, w3g.info.bits_per_sample, ascii(w3g.tags.get("\xa9nam")),
          len(w3g.tags.get("covr") or []), flush=True)
    assert "alac" in w3g.info.codec and w3g.tags.get("soar") == ["Beatles, The"] and len(w3g.tags["covr"]) == 2
    w3rp = os.path.join(w3d, "W3 reparar.mp3"); shutil.copy(w3a, w3rp)
    w3rw = repair.RepairWorker([(w3rp, w3rp, True)]); w3rw.run(); wait(200)
    _w3_check(w3rp, "Nuevo", "reparar mp3 (reemplazar)")
except Exception:
    print("FALLO W3 reparar", ascii(traceback.format_exc()), flush=True)
# ---------------- W3: buscar etiquetas en línea pulsando Enter dos veces no cierra el programa
try:
    import tagsource
    w3dlg = tagsource.TagSourceDialog("musicbrainz", "", "", "", "", w)
    w3dlg.e_title.setText("Yesterday"); w3dlg.e_artist.setText("The Beatles")
    w3dlg.show(); wait(100)
    w3dlg.search(); w3first = w3dlg.w; w3busy = w3first.isRunning(); w3dlg.search(); w3dlg.search()
    # (sin red el primer hilo puede acabar antes del segundo Enter: entonces sí vale una búsqueda nueva)
    assert not w3busy or w3dlg.w is w3first, "se lanzó otra búsqueda con una en marcha"
    w3dlg.close()
    for _ in range(100):   # hasta 20 s: el hilo termina solo aunque la ventana esté cerrada
        wait(200)
        if not tagsource._ALIVE:
            break
    print("W3 tagsource: hilos vivos", len(tagsource._ALIVE), flush=True)
except Exception:
    print("FALLO W3 tagsource", ascii(traceback.format_exc()), flush=True)

# ---------------- W6: actualizaciones (búsqueda periódica, aviso discreto, F8), barra de estado (F7), no_i18n (F6),
# ---------------- instalador (N1: resultado al volver a abrir), entorno (F5), anonimizar (F12), Gemini (E12), cancelar descarga (F11)
# Usa: w, mm, root, wait, shot, cfg (como los demás bloques de capturas.py)
import app_mixin as _am, workers as _wk
from PyQt6.QtCore import QThread
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox


def _close_modals(log):
    """Cierra cualquier cuadro modal que aparezca (para que la prueba nunca se quede colgada) y lo anota."""
    m = QApplication.activeModalWidget()
    if m is not None:
        log.append(m.windowTitle() + " | " + (m.text() if isinstance(m, QMessageBox) else ""))
        if isinstance(m, QMessageBox):
            for b in m.buttons():
                if m.buttonRole(b) == QMessageBox.ButtonRole.RejectRole:
                    b.click()
                    return
        m.reject()


# --- F1: temporizador periódico + reintento
try:
    assert w.upd_timer.isActive(), "el temporizador de 6 h no está en marcha"
    assert w.upd_timer.interval() == 6 * 3600 * 1000, w.upd_timer.interval()
    assert w.upd_retry.isSingleShot() and 20 * 60000 <= w.upd_retry.interval() <= 30 * 60000
    print("W6 actualizaciones: temporizador", w.upd_timer.interval(), "reintento", w.upd_retry.interval(), flush=True)
except Exception:
    print("FALLO W6 temporizador", ascii(traceback.format_exc()), flush=True)

# --- F1: con una versión nueva encontrada «trabajando», aparece el aviso discreto y NO un cuadro modal
try:
    seen = []
    guard = QTimer()
    guard.timeout.connect(lambda: _close_modals(seen))
    guard.start(300)
    fake = {"ok": True, "tag": "v99.0", "url": "", "setup_url": "", "notes": "Novedades de prueba", "page": ""}
    w._upd_manual, w._upd_startup = False, False
    w.on_update_info(fake)
    wait(800)
    assert not w.upd_btn.isHidden(), "no apareció el aviso de actualización"
    assert "99.0" in w.upd_btn.text(), w.upd_btn.text()
    assert not seen, f"se abrió un cuadro modal: {seen}"
    assert str(cfg.value("upd_last_result", "")) == "nueva: 99.0" and cfg.value("upd_last_check", "")
    shot(w, "w6_aviso_actualizacion")
    print("W6 botón actualizar:", ascii(w.upd_btn.text()), "ancho", w.upd_btn.width(), "necesita", w.upd_btn.sizeHint().width(), flush=True)
    assert w.upd_btn.width() >= w.upd_btn.sizeHint().width() - 2, "el botón de actualizar sale recortado"
    # «Más tarde» para esa versión: aunque sea la búsqueda al abrir, no vuelve a salir el cuadro
    w._upd_later = {"99.0"}
    w._upd_manual, w._upd_startup = False, True
    w.on_update_info(fake)
    wait(800)
    assert not seen, f"salió el cuadro aunque se dijo «Más tarde»: {seen}"
    # fallo de red en una búsqueda automática: sin mensajes, se programa el reintento
    w._upd_fails = 0
    w._upd_manual = False
    w.on_update_info({"ok": False, "error": "sin red (prueba)"})
    wait(300)
    assert w.upd_retry.isActive(), "no se programó el reintento"
    assert not seen, f"un fallo automático abrió un cuadro: {seen}"
    assert str(cfg.value("upd_last_result", "")).startswith("error")
    w.upd_retry.stop()
    guard.stop()
    print("W6 aviso discreto:", ascii(w.upd_btn.text()), "último resultado:", ascii(cfg.value("upd_last_result")), flush=True)
    w.upd_btn.hide()
    w._upd_info, w._upd_later, w._upd_fails = None, set(), 0
    for k in ("upd_last_check", "upd_last_result"):
        cfg.remove(k)
except Exception:
    print("FALLO W6 aviso discreto", ascii(traceback.format_exc()), flush=True)

# --- F8: «Buscar actualizaciones» a mano mientras corre la automática: se marca como manual (no se ignora)
try:
    class _Slow(QThread):
        def run(self):
            time.sleep(1.2)
    old_w = getattr(w, "upd_worker", None)
    w.upd_worker = _Slow()
    w._upd_manual = False
    w.upd_worker.start()
    wait(100)
    w.check_updates(manual=True)
    assert w._upd_manual is True, "la búsqueda manual se ignoró"
    assert "Buscando actualizaciones" in w.statusBar().currentMessage()
    w.upd_worker.wait(3000)
    w._clear_checking_msg()
    wait(200)
    assert "Buscando actualizaciones" not in w.statusBar().currentMessage(), "quedó «Buscando actualizaciones…»"
    w._upd_manual = False
    w.upd_worker = old_w
    print("W6 F8: manual marcado durante la automática: OK", flush=True)
except Exception:
    print("FALLO W6 F8", ascii(traceback.format_exc()), flush=True)

# --- F7: un aviso temporal caduca aunque cambie la selección (antes se volvía permanente)
try:
    w.load_folder(os.path.join(root, "MuchosCopia")); wait(800)
    w.list.clearSelection(); w.list.item(0).setSelected(True); wait(400)
    w.statusBar().showMessage("Aviso temporal de prueba", 1500)
    wait(300)
    w.list.item(1).setSelected(True); wait(300)   # cambia el contador «🎵 X de Y»
    m1 = w.statusBar().currentMessage()
    assert "Aviso temporal de prueba" in m1 and "🎵" in m1, ascii(m1)
    wait(2000)
    m2 = w.statusBar().currentMessage()
    assert "Aviso temporal de prueba" not in m2, f"el aviso temporal se quedó fijo: {ascii(m2)}"
    assert "🎵" in m2, ascii(m2)
    w.statusBar().showMessage("Aviso fijo de prueba")
    w.list.item(2).setSelected(True); wait(1800)
    assert "Aviso fijo de prueba" in w.statusBar().currentMessage()
    w.statusBar().clearMessage(); wait(200)
    print("W6 F7: temporal caduca:", ascii(m2), flush=True)
except Exception:
    print("FALLO W6 F7", ascii(traceback.format_exc()), flush=True)

# --- F6: no_i18n y números en los patrones
try:
    i18n.set_lang("en")
    a = QLabel(); a.setText("Tema")
    b = QLabel(); b.setProperty("no_i18n", True); b.setText("Tema")
    c = QLabel(); c.setText("Te espero aquí")
    assert a.text() == "Theme", a.text()
    assert b.text() == "Tema", "una etiqueta marcada no_i18n se tradujo: " + b.text()
    assert c.text() == "Te espero aquí", c.text()
    assert i18n.tr("Las 100 mejores canciones") == "Las 100 mejores canciones"
    assert i18n.tr("120 canciones") == "120 songs"
    assert i18n.tr("🎵 3 de 120 seleccionadas") == "🎵 3 of 120 selected"
    assert w.path_lbl.property("no_i18n") and w.filter_lbl.property("no_i18n")
    print("W6 F6 no_i18n: OK", ascii(b.text()), ascii(c.text()), flush=True)
except Exception:
    print("FALLO W6 no_i18n", ascii(traceback.format_exc()), flush=True)
finally:
    i18n.set_lang("es")

# --- N1: al abrir, si se lanzó el instalador y la versión sigue siendo la vieja, se avisa (y se guarda el registro)
try:
    seen = []
    _guard.stop()   # que la guardia de modales inesperados no se adelante a _close_modals (fallaba a veces)
    home = os.path.expanduser("~")
    with open(w.setup_log_path(), "w", encoding="utf-8") as fh:
        fh.write(f"Log de prueba\nCopiando {home}\\AppData\\Local\\Programs\\Music Manager\\_internal\\x.dll\nError: Abortar\n")
    cfg.setValue("upd_expected", "99.0"); cfg.setValue("upd_expected_time", 0)
    QTimer.singleShot(1200, lambda: _close_modals(seen))
    w.report_setup_result()
    wait(300)
    assert seen and "99.0" in seen[0], f"no avisó de la actualización que no terminó: {seen}"
    assert not cfg.value("upd_expected", ""), "no se limpió la marca"
    fl = str(cfg.value("upd_fail_log", ""))
    assert "Abortar" in fl and home.lower() not in fl.lower(), ascii(fl)
    # y si la versión ya es la nueva: aviso de éxito, sin cuadros
    cfg.setValue("upd_expected", mm.APP_VERSION)
    seen.clear()
    QTimer.singleShot(1200, lambda: _close_modals(seen))
    w.report_setup_result(); wait(1500)
    assert not seen and "✔" in w.statusBar().currentMessage(), (seen, ascii(w.statusBar().currentMessage()))
    for k in ("upd_expected", "upd_expected_time", "upd_expected_from", "upd_fail_log"):
        cfg.remove(k)
    os.remove(w.setup_log_path())
    print("W6 N1: aviso de actualización incompleta: OK", ascii(seen[:1]), flush=True)
except Exception:
    print("FALLO W6 N1", ascii(traceback.format_exc()), flush=True)
finally:
    _guard.start(2500)

# --- F3, F5, F12, F2: modo de instalación, entorno limpio, anonimizar, preparado para cerrar
try:
    assert w.install_scope() in ("/ALLUSERS", "/CURRENTUSER")
    old_env = {k: os.environ.get(k) for k in ("QT_SCALE_FACTOR", "MM_SCALE_SET")}
    os.environ["QT_SCALE_FACTOR"], os.environ["MM_SCALE_SET"] = "1.25", "1"
    env = _am.clean_env_for_child()
    assert "QT_SCALE_FACTOR" not in env and "MM_SCALE_SET" not in env
    os.environ.pop("MM_SCALE_SET")
    assert _am.clean_env_for_child().get("QT_SCALE_FACTOR") == "1.25"   # puesto a mano por la usuaria: se respeta
    for k, v in old_env.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    home = os.path.expanduser("~")
    user = os.environ.get("USERNAME", "")
    txt = _am.anonymize(f"{home.upper()}\\Music\\a.mp3 · {home.replace(os.sep, '/')}/b.mp3 · usuario {user}")
    assert home.lower() not in txt.lower() and "~\\Music" in txt and "~/b.mp3" in txt, ascii(txt)
    assert len(user) < 3 or user.lower() not in txt.lower(), ascii(txt)
    w.pending.clear()
    # en reposo no debe quedar ningún hilo que impida actualizar (si uno trabajara siempre, nunca se podría actualizar)
    for _ in range(50):
        if not w._busy_jobs():
            break
        wait(200)
    assert not w._busy_jobs(), f"tareas que impedirían actualizar: {w._busy_jobs()}"
    print("W6 F3/F5/F12:", w.install_scope(), ascii(txt), "tareas ocupadas:", w._busy_jobs(), flush=True)
except Exception:
    print("FALLO W6 instalar/entorno/anonimizar", ascii(traceback.format_exc()), flush=True)

# --- E12: respuestas bloqueadas de Gemini dan un mensaje claro
try:
    assert _wk.AIBase.gemini_text({"candidates": [{"content": {"parts": [{"text": "hola"}]}}]}) == "hola"
    for bad in ({"promptFeedback": {"blockReason": "SAFETY"}}, {"candidates": [{"finishReason": "SAFETY"}]}):
        try:
            _wk.AIBase.gemini_text(bad)
            raise AssertionError("no avisó")
        except RuntimeError as e_:
            assert "SAFETY" in str(e_) and "Gemini" in str(e_), str(e_)
    assert mm.APP_VERSION in _wk.APP_UA and _wk.LrclibWorker.UA == _wk.APP_UA
    print("W6 E12/E14: OK", flush=True)
except Exception:
    print("FALLO W6 Gemini", ascii(traceback.format_exc()), flush=True)

# --- F11: cancelar la descarga no es un error y borra el archivo a medias
try:
    import pathlib
    big = os.path.join(tempfile.gettempdir(), "mm_w6_grande.bin")
    with open(big, "wb") as fh:
        fh.write(os.urandom(1 << 20) * 60)   # 60 MB
    dest = os.path.join(tempfile.gettempdir(), "mm_w6_descarga.zip")
    res = []
    dw = _wk.UpdateDownloadWorker(pathlib.Path(big).as_uri(), dest)
    dw.progress.connect(lambda g, t: dw.requestInterruption())
    dw.canceled.connect(lambda: res.append("cancelado"))
    dw.failed.connect(lambda m: res.append("fallo: " + m))
    dw.done.connect(lambda p: res.append("hecho"))
    dw.start()
    for _ in range(100):
        wait(100)
        if res and dw.isFinished():
            break
    assert res == ["cancelado"], res
    assert not os.path.exists(dest), "quedó el archivo a medias"
    os.remove(big)
    print("W6 F11: cancelar descarga:", res, flush=True)
except Exception:
    print("FALLO W6 cancelar descarga", ascii(traceback.format_exc()), flush=True)

# ---------------- F1 G1: barras de progreso, casillas de árboles/tablas, cabeceras de tabla, barra de menús, divisor
# (F1-04, F1-05, F1-06, F1-10, F1-21)
try:
    qss = QApplication.instance().styleSheet()
    import re as _re
    assert _re.search(r"QProgressBar::chunk \{[^}]*border-radius: 5px", qss), "F1-04: chunk sin radio 5"
    assert _re.search(r"QProgressBar \{[^}]*border-radius: 5px", qss), "F1-04: barra sin radio 5"
    assert "QTreeView::indicator" in qss and "QTableView::indicator" in qss, "F1-05: sin estilo de casillas en vistas"
    assert "QHeaderView::section:checked" in qss, "F1-06: falta red de seguridad de cabecera"
    assert "qt_menubar_ext_button" in qss, "F1-10: sin estilo del botón «»» de menús"
    assert _re.search(r"QSplitter::handle \{ background: transparent", qss), "F1-21: divisor no transparente"
    print("F1 G1 QSS: ok", flush=True)
except Exception:
    print("FALLO F1 G1 qss", ascii(traceback.format_exc()), flush=True)

# --- F1-04: la ventanita de progreso no cambia de ancho aunque los nombres sean muy distintos
try:
    from PyQt6.QtWidgets import QProgressDialog as _QPD
    _pw, _pshot = [], [False]

    def _peek():
        m = QApplication.activeModalWidget()
        if isinstance(m, _QPD):
            m._expected = True   # que la guardia no la cierre
            _pw.append(m.width())
            if not _pshot[0] and len(_pw) > 3:
                _pshot[0] = True
                m.grab().save(os.path.join(OUT, "f1_g1_progreso.png"))
                print("captura", ascii("f1_g1_progreso"), flush=True)
    _pt = QTimer()
    _pt.timeout.connect(_peek)
    _pt.start(60)
    _names = [os.path.join(root, n) for n in ("a.mp3", "Una canción con un nombre larguísimo que no cabe de ninguna "
                                              "manera en la ventanita de progreso (Extended Remix 2024).mp3",
                                              "b.mp3", "Otra.mp3")]
    w.run_batch("Probando", _names, lambda it: time.sleep(0.4))
    _pt.stop()
    print("F1-04 anchos:", sorted(set(_pw)), flush=True)
    assert _pw, "F1-04: no se vio la ventanita"
    assert min(_pw) >= 380, f"F1-04: más estrecha que 380: {min(_pw)}"
    assert max(_pw) - min(_pw) <= 2, f"F1-04: la ventanita cambia de ancho: {sorted(set(_pw))}"
except Exception:
    print("FALLO F1 G1 progreso", ascii(traceback.format_exc()), flush=True)

# --- F1-05: casillas de «Canciones repetidas» visibles (relleno de acento en la marcada)
try:
    import dupes
    rp = os.path.join(root, "Repetidas")
    if os.path.isdir(rp):
        dlg = dupes.DupesDialog(rp, mm.AUDIO_EXT, w, send2trash=None)
        dlg.scope.setCurrentIndex(1)
        dlg.mode.setCurrentIndex(0)
        dlg.show(); wait(200)
        dlg.start()
        for _ in range(100):
            wait(100)
            if dlg.worker is not None and not dlg.worker.isRunning() and dlg.go.isEnabled():
                break
        wait(300)
        dlg.tree.clearSelection()
        dlg.tree.expandAll()
        wait(200)
        shot(dlg, "f1_g1_casillas")
        acc = QColor(w.palette().color(w.palette().ColorRole.Highlight))
        img = dlg.tree.viewport().grab().toImage()
        found = 0
        for i in range(dlg.tree.topLevelItemCount()):
            top = dlg.tree.topLevelItem(i)
            for j in range(top.childCount()):
                ch = top.child(j)
                if ch.checkState(0) != Qt.CheckState.Checked:
                    continue
                r = dlg.tree.visualItemRect(ch)
                dpr = img.devicePixelRatio()
                n = 0
                for x in range(max(0, r.left()), min(r.left() + 90, r.right())):
                    for y in range(r.top() + 2, r.bottom() - 2):
                        c = img.pixelColor(int(x * dpr), int(y * dpr))
                        if abs(c.red() - acc.red()) + abs(c.green() - acc.green()) + abs(c.blue() - acc.blue()) < 60:
                            n += 1
                found = max(found, n)
        print("F1-05 píxeles de acento en la casilla marcada:", found, flush=True)
        assert found >= 40, f"F1-05: la casilla marcada no se ve rellena de acento ({found})"
        dlg.close(); wait(200)
    else:
        print("F1-05: sin carpeta Repetidas, se omite", flush=True)
except Exception:
    print("FALLO F1 G1 casillas", ascii(traceback.format_exc()), flush=True)

# --- F1-06: cabeceras a la izquierda, sin resaltar; números centrados
try:
    import libtools, picard_tools
    from PyQt6.QtWidgets import QTableWidgetItem as _TWI
    _L = Qt.AlignmentFlag.AlignLeft
    pths = [os.path.join(first, f) for f in sorted(os.listdir(first)) if f.lower().endswith(".mp3")]
    d1 = libtools.TagsFromNameDialog(w, pths)
    d1.show(); wait(400)
    hh = d1.tb.horizontalHeader()
    assert hh.defaultAlignment() & _L, "F1-06: cabecera no alineada a la izquierda (Etiquetas desde el nombre)"
    assert not hh.highlightSections(), "F1-06: la cabecera se resalta al elegir"
    assert d1.tb.horizontalHeaderItem(4).textAlignment() & Qt.AlignmentFlag.AlignHCenter, "F1-06: «Pista» no centrada"
    d1.tb.selectRow(0); wait(200)
    shot(d1, "f1_g1_tabla_etiquetas")
    d1.close()
    d2 = picard_tools.AlbumMatchDialog(w, pths, mm.tech_info)
    d2.show(); wait(300)
    for tb in (d2.rel_tb, d2.map_tb):
        assert tb.horizontalHeader().defaultAlignment() & _L and not tb.horizontalHeader().highlightSections()
    assert d2.rel_tb.horizontalHeaderItem(4).textAlignment() & Qt.AlignmentFlag.AlignHCenter
    d2.rel_tb.setRowCount(1)
    for c, v in enumerate(("Luces de Ciudad", "Aurora Norte", "2021", "XW", "5", "CD", "Sello")):
        d2.rel_tb.setItem(0, c, _TWI(v))
    shot(d2, "f1_g1_tabla_emparejar")
    d2.close()
    print("F1-06: ok", flush=True)
except Exception:
    print("FALLO F1 G1 tablas", ascii(traceback.format_exc()), flush=True)

# --- F1-10 y F1-21: todos los menús a la vista a 1028 px en es/en/ru (también con el aviso de actualización)
try:
    mb = w.menuBar()
    old_size = w.size()

    def menus_ok():
        cw = w._corner.geometry()
        tops = [a for a in mb.actions() if a.isVisible() and a.text()]
        hidden = [a.text() for a in tops if mb.actionGeometry(a).isEmpty() or mb.actionGeometry(a).right() > cw.left()]
        from PyQt6.QtWidgets import QToolButton as _QTB
        ext = mb.findChild(_QTB, "qt_menubar_ext_button")
        if ext is not None and ext.isVisible() and not hidden:
            hidden = ["(botón «»» visible)"]
        return tops, hidden

    for lang in ("es", "en", "ru"):
        w.set_language(lang)
        for upd in (False, True):
            if upd:
                w.show_update_notice("99.0")
            else:
                w.upd_btn.hide()
            for W in (1028, 1366, 1920):
                w.resize(W, 768)
                wait(500)
                tops, hidden = menus_ok()
                s_geo, c_geo = w.search.geometry(), w.chk_sub.geometry()
                print(f"F1-10 {lang} {W} aviso={upd}: menús {len(tops)} ocultos {ascii(hidden)} "
                      f"búsqueda {w.search.width()} casilla {ascii(w.chk_sub.text())}", flush=True)
                assert c_geo.left() >= s_geo.right() + 8, "F1-10: la casilla está pegada a la búsqueda"
                if W < 1200:
                    assert w.chk_sub.text() == "" and w.chk_sub.toolTip(), "F1-10: casilla no compacta"
                    assert w.search.width() == 150
                else:   # tope 210/260; baja un escalón (150, luego solo icono) si los menús no caben
                    assert w.search.width() <= (210 if W < 1600 else 260), "F1-10: búsqueda más ancha que el tope"
                    assert w.chk_sub.text() or (w.search.width() == 150 and w.chk_sub.toolTip()), \
                        "F1-10: casilla sin texto ni tooltip"
                    if not upd and lang != "ru":
                        assert w.chk_sub.text() and w.search.width() == (210 if W < 1600 else 260), \
                            "F1-10: la búsqueda se encogió sin necesidad"
                if W >= 1366:
                    assert not hidden, f"F1-10: menús ocultos a {W}: {hidden}"
                if W == 1028:
                    shot(w, f"f1_g1_menus_{lang}{'_aviso' if upd else ''}")
                    if hidden:
                        print(f"AVISO F1-10 menús en «⋯» a 1028 ({lang}, aviso={upd}):", ascii(hidden), flush=True)
    from PyQt6.QtWidgets import QToolButton as _QTB
    _ext = mb.findChild(_QTB, "qt_menubar_ext_button")
    assert _ext is not None and not _ext.icon().isNull(), "F1-10: el botón de menús ocultos no tiene icono propio"
    w.upd_btn.hide()
    w.set_language("es")
    w.resize(old_size)
    wait(500)
    # F1-21: el divisor entre árbol y lista ya no es una franja gris
    sp = w.main_split
    h = sp.handle(1)
    im = h.grab().toImage()
    c = im.pixelColor(im.width() // 2, im.height() // 2)
    bd = QColor(mm.THEMES["dark"]["border"])
    print("F1-21 color del divisor:", c.name(), "borde del tema:", bd.name(), flush=True)
    assert c.name() != bd.name(), "F1-21: el divisor sigue pintado con @border"
    shot(w, "f1_g1_divisor")
except Exception:
    print("FALLO F1 G1 menus/divisor", ascii(traceback.format_exc()), flush=True)

# ---------------- F1 G2: pestañas/subtítulo de la Cola, «Nada sonando», letra vacía y fila «Reproducir…»
try:
    import miniplayer as _g2
    _g2ok = []

    def _g2chk(cond, what):
        _g2ok.append(bool(cond))
        if not cond:
            print("FALLO F1 G2:", ascii(what), flush=True)

    w.load_folder(root)
    wait(800)
    _g2songs = list(w._all_files)
    if _g2songs and not w.playing_path:
        w.play_file(_g2songs[0])
        wait(1200)
    if w.player is not None:
        w.player.pause()
    w.enter_mini()
    wait(1500)
    g2 = w.mini
    if g2.lib.isVisible():
        g2.close_library()
    if g2.panel.isVisible():
        g2.toggle_lyrics()
    wait(300)
    # F1-23: «Nada sonando»: onda plana sin punto, tiempos «–:–», controles secundarios apagados
    _g2path = w.playing_path
    g2.track_changed(None)
    if w.player is not None:
        g2.on_pos(w.player.position())
        g2.on_dur(w.player.duration())
    wait(300)
    _g2chk(g2.wave.empty, "onda vacía")
    _g2chk(g2.t_pos.text() == _g2.IDLE_T and g2.t_left.text() == _g2.IDLE_T,
           ("tiempos", g2.t_pos.text(), g2.t_left.text()))
    _g2chk(all(b.dim for b in (g2.b_shuffle, g2.b_prev, g2.b_next, g2.b_repeat)), "controles apagados")
    _g2chk(not g2.b_play.dim, "Play sigue blanco")
    shot(g2, "f1_g2_nada_sonando")
    # sin canción, la letra dice «Nada sonando» y no ofrece buscar
    g2.toggle_lyrics()
    wait(300)
    _g2chk(g2.lyr_empty.isVisible() and not g2.b_find_lyr.isVisible(), "letra vacía sin canción")
    shot(g2, "f1_g2_letra_nada")
    g2.toggle_lyrics()
    # vuelve la canción: todo normal otra vez
    g2.track_changed(_g2path)
    wait(600)
    _g2chk(not g2.wave.empty and not g2.b_prev.dim, "vuelve a la normalidad")
    _g2chk(g2.t_pos.text() != _g2.IDLE_T, ("tiempo con canción", g2.t_pos.text()))
    # F1-24: letra vacía centrada con icono y botón «Buscar letra»
    g2.lrc, g2.plain = [], ""
    g2.toggle_lyrics()
    wait(400)
    _g2chk(g2.lyr_empty.isVisible() and not g2.lyr.isVisible(), "estado vacío de la letra")
    _g2chk(g2.b_find_lyr.isVisible(), "botón Buscar letra visible")
    _g2chk(g2.b_find_lyr.height() == 30 and "border-radius: 14px" in g2.b_find_lyr.styleSheet(), "botón píldora")
    _ic = g2.lyr_icon.mapTo(g2.panel, QPoint(g2.lyr_icon.width() // 2, 0)).x()
    _g2chk(abs(_ic - g2.panel.width() // 2) <= 8, ("icono centrado", _ic, g2.panel.width()))
    print("F1-24 letra vacía:", ascii(g2.lyr_msg.text()), ascii(g2.b_find_lyr.text()), flush=True)
    shot(g2, "f1_g2_letra_vacia")
    # «Buscar letra» (sin red): busca la canción que suena, no la elegida en el editor, y no abre cuadros
    import workers as _g2wk
    from PyQt6.QtCore import QThread as _G2QT, pyqtSignal as _g2sig

    class _G2Fake(_G2QT):
        got, finished_all, failed = _g2sig(str, str), _g2sig(), _g2sig(str)
        seen = []

        def __init__(self, jobs, synced=True):
            super().__init__()
            self.jobs = jobs
            _G2Fake.seen.append(jobs)

        def run(self):
            time.sleep(0.2)
            self.got.emit(self.jobs[0][0], "[00:01.00]la la la")
            self.finished_all.emit()
    _g2orig, _g2rl = _g2wk.LrclibWorker, []
    _g2wk.LrclibWorker = _G2Fake
    _g2run = w.run_lyrics
    w.run_lyrics = lambda *a, **k: _g2rl.append(a)
    _g2had = w.pending.get(g2.path, {}).get("lyrics")
    try:
        g2.find_lyrics()
        for _ in range(30):
            wait(100)
            if not (g2._lyr_w and g2._lyr_w.isRunning()):
                break
        wait(200)
        _g2chk(_G2Fake.seen and _G2Fake.seen[-1][0][0] == g2.path, "Buscar letra: canción que suena")
        _g2chk(not _g2rl, "Buscar letra no usa run_lyrics del editor")
        _g2chk(g2.lyr.isVisible() and g2.lrc, "Buscar letra: la letra aparece en el panel")
        _g2chk(g2.b_find_lyr.isEnabled(), "Buscar letra: botón habilitado al terminar")
        _g2chk(not [x for x in QApplication.topLevelWidgets() if x.isVisible() and x.inherits("QDialog")],
               "Buscar letra sin cuadros de mensaje")
    finally:
        _g2wk.LrclibWorker, w.run_lyrics = _g2orig, _g2run
        if _g2had is None:
            w.pending.get(g2.path, {}).pop("lyrics", None)
        w.mark_items()
        g2.lrc, g2.plain = [], ""
    g2.toggle_lyrics()
    # F1-02: pestañas en píldora (borde transparente) y subtítulo en UNA línea
    QTest.mouseClick(g2.a_queue, Qt.MouseButton.LeftButton)
    for _ in range(120):
        wait(250)
        if g2.lib.loaded:
            break
    wait(800)
    lib = g2.lib
    for _k, _b in lib.chips.items():
        _ss = _b.styleSheet()
        _g2chk("border: 1px solid transparent" in _ss and "border: none" not in _ss, ("pestaña", _k))
        _g2chk("rgba(255,255,255,235)" in _ss, ("pestaña elegida", _k))
    lib.set_tab("artists")
    wait(800)
    _sub = lib.h_sub.full_text()
    _g2chk("🌳" not in _sub, ("emoji en el subtítulo", _sub))
    _g2chk(not lib.h_sub.wordWrap(), "subtítulo en una línea")
    _g2chk(lib.h_sub.height() <= lib.h_sub.fontMetrics().height() + 6, ("alto del subtítulo", lib.h_sub.height()))
    print("F1-02 subtitulo:", ascii(_sub), "visible:", ascii(lib.h_sub.text()), flush=True)
    shot(g2, "f1_g2_cola_artistas")
    # F1-25: dentro de un artista, la fila «Reproducir…» no tiene fondo; solo la canción que suena
    arts = [lib.list.item(i) for i in range(lib.list.count())]
    tgt = next((it for it in arts if it.data(mm.Qt.ItemDataRole.UserRole + 1) == "Los Andes Trío"), arts[0] if arts else None)
    if tgt is not None:
        lib.on_click(tgt)
        wait(500)
        if lib.list.count() > 1 and lib.list.item(0).data(mm.Qt.ItemDataRole.UserRole) == "playall":
            lib.on_click(lib.list.item(1))
            wait(1000)
            _img = g2.grab().toImage()
            _dpr = _img.devicePixelRatio() or 1.0

            def _px(row):   # color del fondo a la derecha de la fila (sin texto ni portada)
                rr = lib.list.visualItemRect(lib.list.item(row))
                pt = lib.list.viewport().mapTo(g2, QPoint(rr.right() - 40, rr.center().y()))
                return _img.pixelColor(int(pt.x() * _dpr), int(pt.y() * _dpr))
            _c0, _c1 = _px(0), _px(1)
            _c2 = _px(2) if lib.list.count() > 2 else _c0
            _g2chk(abs(_c0.lightness() - _c2.lightness()) <= 4, ("fila Reproducir sin fondo", _c0.name(), _c2.name()))
            _g2chk(_c1.lightness() > _c0.lightness() + 4, ("la que suena resaltada", _c1.name(), _c0.name()))
            _rr = lib.list.visualItemRect(lib.list.item(0))
            _pt = lib.list.viewport().mapTo(g2, QPoint(_rr.left() + 15, _rr.center().y()))
            _pc = _img.pixelColor(int(_pt.x() * _dpr), int(_pt.y() * _dpr))   # dentro del círculo blanco
            _g2chk(_pc.lightness() > 200, ("círculo blanco del play", _pc.name()))
        shot(g2, "f1_g2_cola_artista")
        lib.set_tab("folders")
        wait(800)
    QTest.mouseClick(g2.a_queue, Qt.MouseButton.LeftButton)
    wait(400)
    # ventanita «solo la portada» sin canción
    g2.enter_compact()
    wait(800)
    g2.track_changed(None)
    wait(300)
    _g2chk(g2.compact.wave.empty and g2.compact.b_prev.dim, "ventanita sin canción")
    _g2chk(g2.compact.t_pos.text() == _g2.IDLE_T, ("ventanita tiempos", g2.compact.t_pos.text()))
    shot(g2.compact, "f1_g2_compacto_vacio")
    g2.track_changed(_g2path)
    wait(400)
    g2.leave_compact()
    wait(500)
    w.exit_mini()
    wait(800)
    # panel celular (mismo reproductor dentro del editor)
    w.mobile.open_panel()
    wait(900)
    inn = w.mobile.inner
    inn.track_changed(None)
    wait(300)
    _g2chk(inn.wave.empty and inn.t_left.text() == _g2.IDLE_T, "panel celular sin canción")
    shot(w.mobile, "f1_g2_panel_vacio")
    inn.track_changed(w.playing_path)
    w.mobile.close_panel()
    wait(500)
    print("F1 G2:", sum(_g2ok), "de", len(_g2ok), "comprobaciones bien", flush=True)
except Exception:
    print("FALLO F1 G2", ascii(traceback.format_exc()), flush=True)

# ---------------- F1 G3: tinte de la barra de abajo (F1-03) y disco sin portada en el tema claro (F1-22)
_g3_th0 = w.theme
try:
    from PyQt6.QtGui import QPalette as _QP
    _bar = w.player_bar
    _tintables = [ch for ch in _bar.findChildren(QWidget) if hasattr(ch, "set_tint")]
    print("F1-03 controles con tinte propio:", len(_tintables), [type(ch).__name__ for ch in _tintables], flush=True)
    assert type(w.btn_mute).__name__ == "GlyphButton", "el altavoz debería dibujarse como los demás botones"
    for _b in (w.btn_play, w.btn_prev, w.btn_next, w.btn_stop, w.btn_fx, w.btn_mute, w.viz):
        assert _b in _tintables, type(_b).__name__
    # 1) con un color de portada verde: todos los botones (y el altavoz) lo guardan y lo pintan
    w.tint_player("#22c55e")
    wait(500)
    shot(_bar, "f1_g3_barra_tinte_verde")
    for _b in (w.btn_play, w.btn_prev, w.btn_next, w.btn_stop, w.btn_fx, w.btn_mute, w.viz):
        if _b.tint is None or _b.tint.name() != "#22c55e":
            print("FALLO F1-03 sin tinte:", type(_b).__name__, _b.tint, flush=True)
    if getattr(w, "wide_viz", None) is not None and w.wide_viz.tint is None:
        print("FALLO F1-03 la onda ancha no tiene tinte", flush=True)
    print("F1-03 hoja de la barra:", ascii(_bar.styleSheet()), flush=True)
    assert "playbtn" not in _bar.styleSheet(), "la regla #playbtn ya no se usa"
    _im = w.btn_play.grab().toImage()
    _px = _im.pixelColor(_im.width() // 2 - 9, _im.height() // 2)   # dentro del círculo, fuera del triángulo blanco
    print("F1-03 color del Play:", _px.name(), flush=True)
    if w.btn_play.isEnabled() and not (_px.green() > _px.red() and _px.green() > _px.blue()):
        print("FALLO F1-03 el Play no sale verde:", _px.name(), flush=True)
    # 2) el volumen cambia de dibujo según el nivel (antes era un icono blanco aparte)
    if w.player is not None:   # sin reproductor integrado on_vol no hace nada
        _v0 = w.vol.value()
        w.vol.setValue(10); wait(150); _k1 = w.btn_mute.kind
        w.vol.setValue(90); wait(150); _k2 = w.btn_mute.kind
        _muted = w.audio.isMuted()
        w.vol.setValue(_v0); wait(150)
        print("F1-03 altavoz:", _k1, _k2, "silenciado:", _muted, flush=True)
        if not _muted and (_k1, _k2) != ("vol1", "vol3"):
            print("FALLO F1-03 el altavoz no cambia de dibujo:", _k1, _k2, flush=True)
    # 3) sin color de portada (opción desactivada): vuelven al color de acento
    w.tint_player(None)
    wait(400)
    shot(_bar, "f1_g3_barra_sin_tinte")
    for _b in _tintables:
        if _b.tint is not None:
            print("FALLO F1-03 tinte que no se quitó:", type(_b).__name__, flush=True)
    assert _bar.styleSheet() == "", ascii(_bar.styleSheet())
    _im = w.btn_play.grab().toImage()
    _px = _im.pixelColor(_im.width() // 2 - 9, _im.height() // 2)
    _ac = w.btn_play.palette().color(_QP.ColorRole.Highlight)
    print("F1-03 Play sin tinte:", _px.name(), "acento:", _ac.name(), flush=True)
    # 4) se vuelve a poner el de la canción que suena (lo mismo que hace el programa al cambiar de tema)
    w.retint()
    wait(300)
    # F1-22: disco sin portada en el tema claro: claro, no un círculo negro
    _th0, _pm0, _pl0 = w.theme, w.disc.pm, w.disc.playing
    w.disc.set_cover(None)
    w.disc.set_playing(False)
    w.set_theme("light")
    wait(1000)
    shot(_bar, "f1_g3_barra_clara")
    shot(w.disc, "f1_g3_disco_claro")
    _im = w.disc.grab().toImage()
    _px = _im.pixelColor(int(_im.width() * 0.22), _im.height() // 2)
    print("F1-22 disco claro:", _px.name(), "luz", _px.lightness(), flush=True)
    if _px.lightness() < 150:
        print("FALLO F1-22 el disco sigue oscuro en el tema claro:", _px.name(), flush=True)
    w.set_theme("dark")
    wait(800)
    shot(w.disc, "f1_g3_disco_oscuro")
    _im = w.disc.grab().toImage()
    _px = _im.pixelColor(int(_im.width() * 0.22), _im.height() // 2)
    print("F1-22 disco oscuro:", _px.name(), "luz", _px.lightness(), flush=True)
    if _px.lightness() > 120:
        print("FALLO F1-22 el disco sin portada no debería ser claro en el tema oscuro:", _px.name(), flush=True)
    # dejar el disco y el tema como estaban para las pruebas siguientes
    w.disc.pm = _pm0
    w.disc.set_playing(_pl0)
    if w.theme != _th0:
        w.set_theme(_th0)
        wait(600)
except Exception:
    print("FALLO F1 G3", ascii(traceback.format_exc()), flush=True)
if w.theme != _g3_th0:   # si algo falló a mitad, no dejar el tema claro puesto para el resto de la batería
    w.set_theme(_g3_th0)
    wait(600)

# ---------------- F1 G4: diálogos y herramientas (F1-01, 14, 15, 16, 17, 18, 26)
def _g4_modal(name, check=None):
    """Captura la ventana modal que se abra, comprueba lo que se pueda y la cierra (como grab_modal).
    La marca como esperada en cuanto aparece, para que la guardia de modales inesperados no la cierre antes."""
    t0 = time.time()
    poll = QTimer()

    def capture(m):
        try:
            m.grab().save(os.path.join(OUT, name + ".png"))
            print("captura", ascii(name), flush=True)
            if check:
                check(m)
        except Exception:
            print("FALLO f1_g4", ascii(name), ascii(traceback.format_exc()), flush=True)
        m.reject()

    def look():
        m = QApplication.activeModalWidget()
        if m is not None:
            poll.stop()
            m._expected = True
            QTimer.singleShot(1200, lambda: capture(m))
        elif time.time() - t0 > 6:
            poll.stop()
            print("FALLO f1_g4", ascii(name), "no se abrió la ventana", flush=True)
    poll.timeout.connect(look)
    poll.start(30)
    _g4_polls.append(poll)


_g4_polls = []


def _g4_row_buttons(dlg):
    """Textos de los QPushButton visibles ordenados de izquierda a derecha (para comprobar el orden del pie)."""
    from PyQt6.QtWidgets import QPushButton as _QPB
    bs = [b for b in dlg.findChildren(_QPB) if b.isVisible()]
    return [b.text() for b in sorted(bs, key=lambda b: (b.mapTo(dlg, b.rect().topLeft()).y() // 20,
                                                        b.mapTo(dlg, b.rect().topLeft()).x()))]


_g4_dir = os.path.join(root, "Synthpop", "Aurora Norte")
try:
    w.load_folder(_g4_dir)
    wait(600)
    _g4_paths = [w.list.item(r).data(mm.PATH_ROLE) for r in range(w.list.count())
                 if w.list.item(r).data(mm.KIND_ROLE) != "dir"][:3]
    w.list.clearSelection()
    for r in range(min(3, w.list.count())):
        w.list.item(r).setSelected(True)
    w.on_select()
    wait(400)
    print("f1_g4 canciones:", len(_g4_paths), flush=True)
except Exception:
    _g4_paths = []
    print("FALLO f1_g4 preparar", ascii(traceback.format_exc()), flush=True)

# F1-01 + F1-18: «Unir» en morado (objectName accent) y rutas de solo lectura sin foco al abrir
try:
    import merge_folders
    from PyQt6.QtWidgets import QLineEdit as _QLE
    dlg = merge_folders.MergeFoldersDialog(w, _g4_dir, root)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_unir")
    print("f1_g4 unir:", ascii(dlg.go.objectName()), "icono:", not dlg.go.icon().isNull(),
          "foco:", type(QApplication.focusWidget()).__name__, flush=True)
    assert dlg.go.objectName() == "accent", dlg.go.objectName()
    assert not dlg.go.icon().isNull(), "el 🔀 no se cambió por icono dibujado"
    assert not dlg.go.text().startswith("🔀"), ascii(dlg.go.text())
    assert not isinstance(QApplication.focusWidget(), _QLE) or not QApplication.focusWidget().isReadOnly(), \
        "una ruta de solo lectura tiene el foco al abrir"
    assert dlg.src_le.focusPolicy() == Qt.FocusPolicy.ClickFocus
    dlg.close()
except Exception:
    print("FALLO f1_g4 unir", ascii(traceback.format_exc()), flush=True)
try:
    import folders_by
    from PyQt6.QtWidgets import QLineEdit as _QLE
    dlg = folders_by.FoldersByDialog(w, _g4_paths, mm.tech_info, folder=_g4_dir)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_separar")
    fw = QApplication.focusWidget()
    print("f1_g4 separar foco:", type(fw).__name__, flush=True)
    assert not (isinstance(fw, _QLE) and fw.isReadOnly()), "la ruta de solo lectura tiene el foco al abrir"
    dlg.close()
except Exception:
    print("FALLO f1_g4 separar", ascii(traceback.format_exc()), flush=True)

# F1-14: columnas de «Etiquetas desde el nombre» y «Organizar»
try:
    import libtools
    from PyQt6.QtWidgets import QHeaderView as _QHV
    dlg = libtools.TagsFromNameDialog(w, _g4_paths)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_etiquetas_nombre")
    hh = dlg.tb.horizontalHeader()
    ws = [dlg.tb.columnWidth(c) for c in range(dlg.tb.columnCount())]
    print("f1_g4 etiquetas anchos:", ws, flush=True)
    assert hh.sectionResizeMode(0) == _QHV.ResizeMode.Stretch and hh.sectionResizeMode(2) == _QHV.ResizeMode.Stretch
    assert ws[0] > ws[4] and ws[2] > ws[5], ws          # Archivo y Título más anchos que Pista y Año
    assert ws[4] <= 80 and ws[5] <= 80, ws
    dlg.close()
    dlg = libtools.OrganizeDialog(w, _g4_dir, mm.AUDIO_EXT)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_organizar")
    ws = [dlg.tb.columnWidth(c) for c in range(dlg.tb.columnCount())]
    print("f1_g4 organizar anchos:", ws, flush=True)
    assert ws[0] > ws[1] and ws[2] > ws[1], ws
    dlg.close()
except Exception:
    print("FALLO f1_g4 columnas", ascii(traceback.format_exc()), flush=True)

# F1-15: puntos de la bienvenida, todos «●» del mismo tamaño y el activo en el color de acento
def _g4_welcome(m):
    from PyQt6.QtWidgets import QLabel as _QL
    d = m.findChild(_QL, "welcomedots")
    txt = d.text() if d is not None else ""
    print("f1_g4 bienvenida puntos:", ascii(txt[:200]), flush=True)
    assert d is not None and "○" not in txt and txt.count("●") >= 2, ascii(txt)
    assert m.palette().color(m.palette().ColorRole.Highlight).name() in txt, "el punto activo no va en el acento"
_g4_modal("f1_g4_bienvenida", _g4_welcome)
try:
    w.show_welcome()
except Exception:
    print("FALLO f1_g4 bienvenida", ascii(traceback.format_exc()), flush=True)

# F1-16: Convertir y YouTube sin barra ni registro vacíos al abrir; aparecen al empezar
try:
    import convert, ytdl
    dlg = convert.ConvertDialog(list(_g4_paths), w)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_convertir")
    print("f1_g4 convertir:", dlg.width(), "x", dlg.height(), "barra:", dlg.bar.isVisible(), "registro:",
          dlg.log.isVisible(), flush=True)
    assert not dlg.bar.isVisible() and not dlg.log.isVisible()
    assert dlg.height() < 420, dlg.height()
    dlg.close()
    dlg = ytdl.YoutubeDialog(_g4_dir, w)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_youtube")
    h0 = dlg.height()
    assert not dlg.bar.isVisible() and not dlg.logbox.isVisible()
    dlg.url.setText("https://www.deezer.com/track/1")   # no descarga nada: solo muestra el aviso en el registro
    dlg.start()
    wait(300)
    shot(dlg, "f1_g4_youtube_registro")
    print("f1_g4 youtube:", h0, "->", dlg.height(), "registro:", dlg.logbox.isVisible(), flush=True)
    assert dlg.logbox.isVisible() and not dlg.bar.isVisible() and dlg.height() >= 420
    dlg.close()
except Exception:
    print("FALLO f1_g4 convertir/youtube", ascii(traceback.format_exc()), flush=True)

# F1-17 + F1-26: Mejorar portada (acento en «Mejorar», mismos marcos, sin «Después» repetido)
try:
    import upscale
    dlg = upscale.UpscaleDialog(w, _g4_paths[:1], cover("#ff5f6d", "#ffc371", "Luces de Ciudad"))
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_mejorar")
    print("f1_g4 mejorar:", ascii(dlg.go.objectName()), ascii(dlg.use.objectName()), "después:",
          ascii(dlg.after.text()), dlg.lb_after.isVisible(), flush=True)
    assert dlg.go.objectName() == "accent" and dlg.use.objectName() != "accent"
    assert not dlg.lb_after.isVisible() and "Después" not in dlg.after.text()
    pm = dlg.before.pixmap()
    assert pm is not None and not pm.isNull() and pm.width() <= 298, "la imagen tapa el marco de «Antes»"
    from PyQt6.QtGui import QImage as _QI
    dlg.on_done(_QI.fromData(cover("#22c1c3", "#fdbb2d", "Hecho")), "")   # simula el resultado (sin descargar el motor)
    wait(300)
    shot(dlg, "f1_g4_mejorar_hecho")
    print("f1_g4 mejorar hecho:", ascii(dlg.go.objectName()), ascii(dlg.use.objectName()), ascii(dlg.lb_after.text()), flush=True)
    assert dlg.use.objectName() == "accent" and dlg.go.objectName() == "" and dlg.lb_after.isVisible()
    dlg.result = None
    dlg.close()
except Exception:
    print("FALLO f1_g4 mejorar", ascii(traceback.format_exc()), flush=True)

# F1-17: «Reportar un problema» → [Copiar] … [Abrir en GitHub][Cerrar]
def _g4_report(m):
    order = _g4_row_buttons(m)
    print("f1_g4 reportar botones:", ascii(order), flush=True)
    gh = [i for i, t in enumerate(order) if "GitHub" in t]
    cl = [i for i, t in enumerate(order) if t in ("Cerrar", "Close", "Закрыть")]
    assert gh and cl and gh[-1] < cl[-1], ascii(order)
_g4_modal("f1_g4_reportar", _g4_report)
try:
    w.report_problem()
except Exception:
    print("FALLO f1_g4 reportar", ascii(traceback.format_exc()), flush=True)

# F1-17: «Quitar paréntesis» con «Cerrar» (no «Cancelar») y sin medio cuadro vacío
def _g4_parens(m):
    order = _g4_row_buttons(m)
    print("f1_g4 parentesis:", m.height(), ascii(order), flush=True)
    assert not any(t in ("Cancelar", "Cancel") for t in order), ascii(order)
    assert m.height() <= 540
_g4_modal("f1_g4_parentesis", _g4_parens)
try:
    w.open_strip_parens(list(_g4_paths))
except Exception:
    print("FALLO f1_g4 parentesis", ascii(traceback.format_exc()), flush=True)

# F1-17: «Canciones repetidas»: borrar con objectName danger (rojo cuando core.py tenga la regla)
try:
    import dupes
    dlg = dupes.DupesDialog(_g4_dir, mm.AUDIO_EXT, w)
    i18n.retranslate(dlg)
    dlg.show()
    wait(400)
    shot(dlg, "f1_g4_repetidas")
    print("f1_g4 repetidas:", ascii(dlg.btn_del.objectName()), flush=True)
    assert dlg.btn_del.objectName() == "danger"
    dlg.close()
except Exception:
    print("FALLO f1_g4 repetidas", ascii(traceback.format_exc()), flush=True)

# F1-26: Navidrome más bajo, Reparar ajustado a las canciones, Ajustes de la canción con un solo pie
try:
    import navidrome, repair, fx
    dlg = navidrome.NavidromeDialog(w, _g4_dir, mm.AUDIO_EXT, mm.read_tags, mm.inspect_file, mm.find_folder_image)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_navidrome")
    print("f1_g4 navidrome alto:", dlg.height(), flush=True)
    assert dlg.height() < 600, dlg.height()
    dlg.close()
    dlg = repair.RepairDialog(w, _g4_paths)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_reparar")
    print("f1_g4 reparar:", dlg.height(), "lista:", dlg.lst.height(), flush=True)
    assert dlg.lst.height() <= 260 and dlg.height() < 520
    dlg.close()
    dlg = fx.FxDialog(_g4_paths[0], w)
    i18n.retranslate(dlg)
    dlg.show()
    wait(500)
    shot(dlg, "f1_g4_ajustes_cancion")
    r = dlg.rows["volume"]
    gap = r.val.mapTo(dlg, r.val.rect().topLeft()).x() - (r.s.mapTo(dlg, r.s.rect().topLeft()).x() + r.s.width())
    ys = {b.mapTo(dlg, b.rect().topLeft()).y() for b in (dlg.btn_prev, dlg.btn_new, dlg.btn_rep)}
    print("f1_g4 fx: hueco valor-barra", gap, "filas de botones", len(ys), "marca", r.s.mark,
          "orden:", ascii(_g4_row_buttons(dlg)[-5:]), flush=True)
    assert gap <= 24, gap
    assert len(ys) == 1, "los botones siguen en dos filas"
    assert r.s.mark == 0 and r.s.minimum() == -20 and r.s.maximum() == 12   # el rango no cambia
    assert dlg.btn_rep.x() < dlg.btn_new.x()
    dlg.close()
except Exception:
    print("FALLO f1_g4 herramientas", ascii(traceback.format_exc()), flush=True)

# F1-26: el botón redondo ☰ no tapa la barra de color del espectrograma
try:
    w.open_spectrum()
    wait(2500)
    shot(w, "f1_g4_espectro")
    m_ = w.spec_pane.layout().contentsMargins()
    print("f1_g4 espectro margen derecho:", m_.right(), "fab visible:", w.pl_fab.isVisible(), flush=True)
    assert m_.right() >= 52
    w.close_spectrum()
    wait(300)
except Exception:
    print("FALLO f1_g4 espectro", ascii(traceback.format_exc()), flush=True)

# ---------------- F1 G5: ventana principal (plurales, barra de estado, ruta, Géneros/Letra, chips, Detalles, De/A, árbol)
try:
    from PyQt6.QtWidgets import QScrollArea as _G5SA
    from PyQt6.QtGui import QIcon as _G5Icon
    _g5_fail = []

    def _g5(cond, what):
        if not cond:
            _g5_fail.append(what)
            print("FALLO F1-G5", ascii(what), flush=True)

    _g5_lang = i18n.CUR
    _g5_dir = os.path.join(root, "Synthpop", "Aurora Norte")
    w.set_view_mode("icons")
    w.resize(1366, 768)
    w.load_folder(_g5_dir)
    wait(800)

    # F1-07: plurales en los tres idiomas
    _g5(i18n.plural(1, "canción") == "1 canción" and i18n.plural(3, "canción") == "3 canciones", "plural es")
    i18n.set_lang("en")
    _g5(i18n.plural(1, "canción") == "1 song" and i18n.plural(3, "canción") == "3 songs", "plural en")
    _g5(i18n.tr("1 de 5 seleccionada") == "1 of 5 selected", "contador en inglés: " + i18n.tr("1 de 5 seleccionada"))
    i18n.set_lang("ru")
    _g5([i18n.plural(n, "canción") for n in (1, 3, 5, 21)] == ["1 песня", "3 песни", "5 песен", "21 песня"], "plural ru")
    i18n.set_lang(_g5_lang)
    w.list.clearSelection()
    w.list.item(0).setSelected(True)
    w.on_select()
    wait(300)
    _g5("1 de" in w._sel_text and "seleccionada" in w._sel_text and "seleccionadas" not in w._sel_text,
        "contador 1 seleccionada: " + w._sel_text)
    w.list.clearSelection()
    wait(300)
    _g5(w._sel_text.endswith(" canciones") and "(s)" not in w._sel_text, "contador sin selección: " + w._sel_text)
    print("F1-07 contador:", ascii(w._sel_text), flush=True)

    # F1-08: aviso largo recortado con «…» antes del reproductor, completo en el tooltip y en currentMessage()
    w.list.item(1).setSelected(True)
    wait(800)   # que los avisos que provoca cambiar la selección pasen antes de poner el nuestro
    _g5_long = "Segundo árbol activado: arrastra canciones o carpetas de un árbol al otro, o elige en «De» y pulsa «Enviar». " * 2
    w.statusBar().showMessage(_g5_long)
    wait(300)
    print("F1-08 aviso:", ascii(w.statusBar().currentMessage()[:60]), ascii(w._sb_shown[0][-30:]), flush=True)
    _g5_shown = w._sb_shown[0]
    _g5_free = w.player_bar.x() - 8 if w.player_bar.isVisible() else w.statusBar().width()
    _g5(w.statusBar().fontMetrics().horizontalAdvance(_g5_shown) <= _g5_free, "aviso no cabe antes del reproductor")
    _g5(_g5_shown.endswith("…") and w._sb_tip[0].rstrip().endswith(_g5_long.strip()[-20:]), "aviso sin «…» o sin tooltip")
    # el tooltip solo sale sobre la zona del aviso (no sobre el reproductor ni el aviso de cambios)
    _g5(not w.player_bar.isVisible() or w._sb_tip[1].right() < w.player_bar.x(), "tooltip del aviso encima del reproductor")
    _g5(w.statusBar().toolTip() == "", "la barra entera tiene tooltip (debe salir solo sobre el aviso)")
    _g5(w.statusBar().currentMessage().rstrip().endswith(_g5_long.strip()[-20:]), "currentMessage() debe dar el texto entero")
    shot(w, "f1_g5_barra")
    w.resize(1000, 700)          # al encoger la ventana se vuelve a recortar
    wait(500)
    _g5(w.statusBar().fontMetrics().horizontalAdvance(w._sb_shown[0]) <= max(60, w.player_bar.x() - 8),
        "aviso no se recorta de nuevo al encoger")
    shot(w, "f1_g5_barra_estrecha")
    w.statusBar().showMessage("")

    # F1-09: ruta recortada al ancho real (sin mínimo de 200) y entera con la ventana ancha
    _g5_pl = w.path_lbl
    _g5(_g5_pl.fontMetrics().horizontalAdvance(_g5_pl.text()) <= max(10, _g5_pl.contentsRect().width()),
        f"ruta más ancha que su sitio: {_g5_pl.width()} px")
    _g5(_g5_pl.fullText() == w.current_dir, "la ruta completa no se guarda")
    print("F1-09 ruta (1000 px):", ascii(_g5_pl.text()), _g5_pl.width(), flush=True)
    shot(w, "f1_g5_ruta_estrecha")
    w.resize(2200, 900)
    wait(600)
    print("F1-09 ruta (ancha):", ascii(_g5_pl.text()), _g5_pl.width(), "ventana", w.width(), flush=True)
    if _g5_pl.width() > _g5_pl.fontMetrics().horizontalAdvance(w.current_dir) + 10:
        _g5(_g5_pl.text() == w.current_dir, "con sitio de sobra la ruta sigue recortada")
    shot(w, "f1_g5_ruta_ancha")
    w.resize(1366, 768)
    wait(500)

    # F1-12: chips todos con iconito o todos sin él; «varios» en cursiva gris
    w.list.clearSelection()
    w.list.item(0).setSelected(True)
    w.on_select()
    wait(600)
    _g5_icons = {not w.tech[k].text()[:1].isalnum() for k in w.tech if w.tech[k].text() not in ("", "—")}
    _g5(len(_g5_icons) <= 1, "chips mezclados con y sin icono: " + " | ".join(w.tech[k].text() for k in w.tech))
    print("F1-12 chips:", ascii([w.tech[k].text() for k in w.tech]), flush=True)
    shot(w, "f1_g5_chips")
    for r in range(min(3, w.list.count())):
        w.list.item(r).setSelected(True)
    w.on_select()
    wait(600)
    _g5(bool(w.tech["key"].property("multi")) and ("varios" in w.tech["key"].text() or "…" in w.tech["key"].text()),
        "tonalidad con varias canciones no sale como «varios»: " + w.tech["key"].text())
    _g5(w.tech["key"].font().italic() or bool(w.tech["key"].property("multi")), "«varios» no va en cursiva")
    _g5(all(w.inputs[k].placeholderText() != "-" for k in w.inputs), "queda algún «-» como marcador vacío")
    shot(w, "f1_g5_chips_varios")

    # F1-11: Géneros y Letra sin título doble ni barra horizontal
    _g5_sa = w.right_stack.widget(0)
    _g5(isinstance(_g5_sa, _G5SA) and _g5_sa.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
        "Géneros con barra horizontal")
    _g5(w.ai_box.title() == "" and w.lyr_box.title() == "", "los marcos siguen con título")
    _g5(not w.ai_hint.isHidden() and w.ai_hint.text() != "", "falta el texto «Reconocer géneros con IA» dentro del marco")
    shot(w, "f1_g5_generos")
    w.list.clearSelection()
    w.list.item(0).setSelected(True)
    w.on_select()
    w.show_right_tab(1)
    wait(500)
    _g5(w.lyr_status.text()[:1] not in ("✘", "✔", "✎") and (w.lyr_status_ic.isVisible() or not w.lyr_status.text()),
        "estado de la letra con símbolo de texto: " + w.lyr_status.text())
    for b_ in (w.btn_lyr_web, w.btn_lyr_paste):
        _g5(b_.sizeHint().width() <= b_.width() + 1,
            f"botón de Letra cortado: {b_.text()} ({b_.width()} px, necesita {b_.sizeHint().width()})")
    shot(w, "f1_g5_letra")
    w.show_right_tab(0)

    # F1-13: Detalles: Nombre de archivo y Título llenan el sitio libre; sin barra si todo cabe
    w.resize(2200, 900)
    w.set_view_mode("details")
    wait(900)
    _g5_h = w.details.header if hasattr(w, "details") else None
    if _g5_h is not None:
        _g5_vw = w.list.viewport().width()
        print("F1-13 detalles: largo cabecera", _g5_h.length(), "vista", _g5_vw, flush=True)
        _g5(_g5_h.length() <= _g5_vw + 2 or not any(_g5_h.sectionSize(i) > w.details.flex_base.get(i, 0)
                                                    for i in w.details.flex_base),
            "sobra sitio pero sale barra horizontal")
        _g5(_g5_h.length() >= _g5_vw - 2 or _g5_h.length() > sum(w.details.flex_base.values()),
            "las columnas no llenan el ancho")
    else:
        print("F1-13: no encuentro la vista Detalles (w.details)", flush=True)
    shot(w, "f1_g5_detalles_ancho")
    w.resize(1028, 768)
    wait(700)
    shot(w, "f1_g5_detalles_estrecho")
    w.set_view_mode("icons")
    w.resize(1366, 768)
    wait(500)

    # F1-19: panel «De / A» en una línea por fila, recortado por el medio y sin 📁
    w.act_tree2.setChecked(True)
    wait(600)
    w.update_xfer()
    wait(300)
    _g5(not w.xfer_lbl.wordWrap() and "📁" not in w.xfer_lbl.fullText(), "De/A partido o con 📁: " + w.xfer_lbl.fullText())
    _g5(w.xfer_lbl.fontMetrics().horizontalAdvance(w.xfer_lbl.text()) <= max(10, w.xfer_lbl.contentsRect().width()),
        "nombre de «De» más ancho que su sitio")
    print("F1-19 De:", ascii(w.xfer_lbl.text()), "A:", ascii(w.xfer_lbl_a.text()), flush=True)
    shot(w, "f1_g5_de_a")
    w.act_tree2.setChecked(False)
    wait(400)

    # F1-20: cabecera «Carpetas» con margen, raíces sin «📌 »/«🎵 » de texto y carpeta elegida sin aclararse
    _g5_hd = w.pane_titles[w.tree]
    _g5(_g5_hd.contentsMargins().left() >= 8, "la cabecera del árbol sigue pegada al borde")
    _g5_roots = [w.tree.topLevelItem(i).text(0) for i in range(w.tree.topLevelItemCount())]
    _g5(not any(t.startswith(("📌", "🎵")) for t in _g5_roots), "raíces con emoji de texto: " + repr(_g5_roots))
    _g5n = w.folder_icon.pixmap(16, 16, _G5Icon.Mode.Normal).toImage()
    _g5s = w.folder_icon.pixmap(16, 16, _G5Icon.Mode.Selected).toImage()
    _g5(_g5n == _g5s, "el icono de carpeta cambia al elegirla")
    print("F1-20 raíces:", ascii(_g5_roots), flush=True)
    shot(w, "f1_g5_arbol")
    print("F1 G5:", "OK" if not _g5_fail else f"{len(_g5_fail)} fallo(s)", flush=True)
except Exception:
    print("FALLO F1 G5", ascii(traceback.format_exc()), flush=True)
    try:
        i18n.set_lang(_g5_lang)
    except Exception:
        pass

# ---------------- modo sencillo
try:
    w.load_folder(os.path.join(root, "Synthpop", "Aurora Norte")) if os.path.isdir(os.path.join(root, "Synthpop", "Aurora Norte")) else None
    wait(600)
    if w.list.count():
        w.list.setCurrentRow(0); w.list.item(0).setSelected(True)
    wait(400)
    w.act_simple.trigger()
    wait(600)
    print("sencillo:", w.simple_mode(), "herramientas visibles:", w.menu_tools.menuAction().isVisible(),
          "chips:", w.tech_chips.isVisible(), "comentario:", w.field_widgets["comment"][1].isVisible(),
          "guardar:", w.save_btn.isVisible(), "ia:", w.btn_ai.isVisible(), flush=True)
    assert w.simple_mode() and not w.menu_tools.menuAction().isVisible() and not w.tech_chips.isVisible()
    assert w.save_btn.isVisible() and w.inputs["title"].isVisible()
    shot(w, "17_modo_sencillo")
    w.act_simple.trigger()
    wait(400)
    assert not w.simple_mode() and w.menu_tools.menuAction().isVisible() and w.tech_chips.isVisible()
    print("sencillo quitado ok", flush=True)
except Exception:
    print("FALLO sencillo", ascii(traceback.format_exc()), flush=True)
w.set_theme("light")
wait(1200)
shot(w, "10_principal_claro")
w.set_theme("dark")
cfg.clear()
print("listo")
os._exit(0)
