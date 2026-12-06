#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TRANG WEB SO SANH BAN VE PDF  (dung chung voi so_sanh_ban_ve.py)

Cai dat (1 lan, trong venv):
    pip install flask pymupdf numpy opencv-python
Chay:
    python web_app.py
Roi mo trinh duyet:  http://127.0.0.1:5000
"""
import os
import tempfile
import uuid
import webbrowser
from threading import Timer

import shutil
import time

from flask import Flask, Response, abort, request, send_file
from werkzeug.utils import secure_filename

import so_sanh_ban_ve as core

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # toi da 200 MB moi lan
WORK = os.path.join(tempfile.gettempdir(), "so_sanh_ban_ve")
os.makedirs(WORK, exist_ok=True)

# Mat khau (tuy chon): dat bien moi truong APP_PASSWORD tren server.
# Trinh duyet se hoi ten dang nhap (go gi cung duoc) + mat khau.
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")


@app.before_request
def check_password():
    if not APP_PASSWORD:
        return None
    auth = request.authorization
    if auth and auth.password == APP_PASSWORD:
        return None
    return Response("Can mat khau.", 401, {"WWW-Authenticate": 'Basic realm="So sanh ban ve"'})


def cleanup(max_age_h=2):
    """Xoa ket qua cu hon 2 gio de khong day o dia server."""
    now = time.time()
    for name in os.listdir(WORK):
        p = os.path.join(WORK, name)
        if os.path.isdir(p) and now - os.path.getmtime(p) > max_age_h * 3600:
            shutil.rmtree(p, ignore_errors=True)

PAGE = """<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">
<title>So sánh bản vẽ PDF</title>
<style>
body{font-family:-apple-system,Segoe UI,Arial,sans-serif;background:#f4f5f7;margin:0;color:#222}
.box{max-width:640px;margin:60px auto;background:#fff;border-radius:12px;padding:32px;
     box-shadow:0 2px 12px rgba(0,0,0,.08)}
h1{font-size:22px;margin:0 0 20px}
label{display:block;font-weight:600;margin:16px 0 6px}
.old{color:#c00}.new{color:#080}
input[type=file]{width:100%;padding:10px;border:1px dashed #bbb;border-radius:8px;background:#fafafa}
details{margin-top:16px;font-size:14px;color:#555}
details input{width:70px}
button{margin-top:24px;width:100%;padding:12px;font-size:16px;border:0;border-radius:8px;
       background:#1f7a4d;color:#fff;cursor:pointer}
button:disabled{background:#999}
.err{color:#c00;margin-top:12px}
</style></head><body><div class="box">
<h1>So sánh 2 bản vẽ PDF</h1>
<form method="post" action="/compare" enctype="multipart/form-data"
      onsubmit="var b=document.getElementById('go');b.disabled=true;b.textContent='Đang so sánh... (vài giây)'">
  <label class="old">Bản CŨ (vd indice C)</label>
  <input type="file" name="old" accept=".pdf" required>
  <label class="new">Bản MỚI (vd indice D)</label>
  <input type="file" name="new" accept=".pdf" required>
  <details><summary>Tùy chọn nâng cao</summary>
    <p>Độ phân giải (DPI): <input type="number" name="dpi" value="150" min="72" max="400">
       &nbsp; Dung sai nét (px): <input type="number" name="tol" value="2" min="0" max="10"></p>
  </details>
  <button id="go" type="submit">SO SÁNH</button>
  __ERR__
</form></div></body></html>"""


@app.get("/")
def index():
    return PAGE.replace("__ERR__", "")


@app.post("/compare")
def compare():
    fo, fn = request.files.get("old"), request.files.get("new")
    if not fo or not fn or not fo.filename or not fn.filename:
        return PAGE.replace("__ERR__", "<p class='err'>Chọn đủ 2 file PDF.</p>"), 400
    cleanup()
    job = uuid.uuid4().hex[:12]
    d = os.path.join(WORK, job)
    os.makedirs(d)
    p_old = os.path.join(d, "CU_" + (secure_filename(fo.filename) or "old.pdf"))
    p_new = os.path.join(d, "MOI_" + (secure_filename(fn.filename) or "new.pdf"))
    fo.save(p_old)
    fn.save(p_new)
    try:
        dpi = max(72, min(400, int(request.form.get("dpi", 150))))
        tol = max(0, min(10, int(request.form.get("tol", 2))))
        html_path, pdf_path, _ = core.run(p_old, p_new, d, dpi=dpi, tol=tol, log=lambda s: None)
    except Exception as ex:
        return PAGE.replace("__ERR__", f"<p class='err'>Lỗi khi đọc PDF: {ex}</p>"), 500

    with open(html_path, encoding="utf-8") as f:
        report = f.read()
    bar = (f"<div style='position:sticky;top:0;background:#fff;padding:10px 0;border-bottom:1px solid #ddd;"
           f"z-index:9'><a href='/'>← So sánh file khác</a> &nbsp;|&nbsp; "
           f"<a href='/download/{job}/pdf'>⬇ Tải PDF khoanh vùng</a> &nbsp;|&nbsp; "
           f"<a href='/download/{job}/html'>⬇ Tải báo cáo HTML</a></div>")
    return report.replace("<body>", "<body>" + bar, 1)


@app.get("/download/<job>/<kind>")
def download(job, kind):
    if not job.isalnum():
        abort(404)
    d = os.path.join(WORK, job)
    if not os.path.isdir(d):
        abort(404)
    ext = "_khoanh_vung.pdf" if kind == "pdf" else ".html"
    for f in os.listdir(d):
        if f.startswith("SoSanh_") and f.endswith(ext) and (kind == "pdf" or not f.endswith(".pdf")):
            return send_file(os.path.join(d, f), as_attachment=True,
                             download_name=f.replace("CU_", "").replace("MOI_", ""))
    abort(404)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    print(f"Mo trinh duyet: http://127.0.0.1:{port}   (Ctrl+C de tat)")
    app.run(host="127.0.0.1", port=port, debug=False)
