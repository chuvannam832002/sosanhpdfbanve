#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SO SANH 2 BAN VE PDF  (vd: VET21B indice C  <->  VET21B indice D)

Ket qua:
  1. Bao cao HTML: liet ke thay doi trong bang (REPERE / OSSATURE ...), chu thay doi,
     va anh chong (overlay) tung trang:  DO = chi co o ban CU (bi xoa),
                                          XANH = chi co o ban MOI (them vao),
                                          XAM = giong nhau.
  2. File PDF cua ban MOI co khung do khoanh vung thay doi (de in / gui khach).

Cai dat (1 lan):
    pip install pymupdf numpy opencv-python

Chay:
    python so_sanh_ban_ve.py  BAN_CU.pdf  BAN_MOI.pdf          (dong lenh)
    python so_sanh_ban_ve.py                                    (mo cua so chon file)

Tuy chon:
    --dpi 150        do phan giai khi so hinh (cao hon = chi tiet hon, cham hon)
    --tol 2          dung sai lech net ve (pixel) de bo qua sai khac do khu rang cua
    --min-area 30    bo qua vung thay doi nho hon (pixel^2)
    --out THU_MUC    thu muc xuat ket qua (mac dinh: canh file moi)
"""
import argparse
import base64
import html
import os
import re
import sys
from collections import Counter

import cv2
import numpy as np
import pymupdf  # PyMuPDF

# ------------------------------------------------------------------ so sanh CHU

# Ma ky hieu dung lam "khoa" cho 1 dong bang: vd OS-VET21B0101-1, VET21B0101-1
KEY_RE = re.compile(r"^(?=[A-Z0-9_\-<>]*\d)(?=[A-Z0-9_\-<>]*[A-Z])[A-Z0-9_\-<>]{6,}$")


def page_lines(page, y_tol=3.0, gap=45.0):
    """Ghep cac tu cung hang ngang (theo toa do) thanh dong; tach dong khi
    khoang trong ngang > gap (pt) de khong dinh chu o xa vao bang."""
    words = [w for w in page.get_text("words") if w[4].strip()]
    words.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    rows, cur, cy = [], [], None
    for w in words:
        yc = (w[1] + w[3]) / 2
        if cy is not None and abs(yc - cy) > y_tol:
            rows.append(cur); cur = []
        cur.append(w); cy = yc if len(cur) == 1 else cy
    if cur:
        rows.append(cur)
    lines = []
    for r in rows:
        r.sort(key=lambda w: w[0])
        seg = [r[0]]
        for w in r[1:]:
            if w[0] - seg[-1][2] > gap:
                lines.append(" ".join(x[4] for x in seg)); seg = []
            seg.append(w)
        lines.append(" ".join(x[4] for x in seg))
    return lines


def table_rows(lines):
    """Dong bang dang 'KHOA gia_tri1 gia_tri2 ...' -> {khoa: [gia tri]}"""
    rows = {}
    for ln in lines:
        tok = ln.split(" ")
        if len(tok) >= 2 and KEY_RE.match(tok[0]):
            # 1 khoa co the xuat hien o nhieu bang (REPERE L H X va REPERE OSSATURE)
            k = tok[0]
            n = 1
            while (k if n == 1 else f"{k} #{n}") in rows:
                n += 1
            rows[k if n == 1 else f"{k} #{n}"] = tok[1:]
    return rows


def compare_text(page_a, page_b):
    la, lb = page_lines(page_a), page_lines(page_b)
    ra, rb = table_rows(la), table_rows(lb)

    table_changes = []  # (khoa, kieu, chi tiet)
    for k in sorted(set(ra) | set(rb)):
        if k not in rb:
            table_changes.append((k, "XOA", " ".join(ra[k])))
        elif k not in ra:
            table_changes.append((k, "THEM", " ".join(rb[k])))
        elif ra[k] != rb[k]:
            diffs = []
            for i in range(max(len(ra[k]), len(rb[k]))):
                va = ra[k][i] if i < len(ra[k]) else "∅"
                vb = rb[k][i] if i < len(rb[k]) else "∅"
                if va != vb:
                    diffs.append(f"cot {i + 2}: {va} → {vb}")
            table_changes.append((k, "SUA", "; ".join(diffs)))

    # Chu con lai (khong thuoc bang): so theo tu, bo qua thu tu xuat hien
    keyed_a = {ln for ln in la if ln.split(" ")[0] in {x.split(" #")[0] for x in ra}}
    keyed_b = {ln for ln in lb if ln.split(" ")[0] in {x.split(" #")[0] for x in rb}}
    wa = Counter(w for ln in la if ln not in keyed_a for w in ln.split(" "))
    wb = Counter(w for ln in lb if ln not in keyed_b for w in ln.split(" "))
    removed = sorted((wa - wb).elements())
    added = sorted((wb - wa).elements())
    return table_changes, removed, added


# ------------------------------------------------------------------ so sanh HINH

def render_gray(page, dpi):
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()


def align(img_b, img_a):
    """Bu lech dich chuyen nho giua 2 ban (vd khung ten bi xe dich)."""
    try:
        fa = np.float32(255 - img_a)
        fb = np.float32(255 - img_b)
        (dx, dy), resp = cv2.phaseCorrelate(fa, fb)
        if resp > 0.1 and (abs(dx) > 0.5 or abs(dy) > 0.5) and abs(dx) < 50 and abs(dy) < 50:
            m = np.float32([[1, 0, -dx], [0, 1, -dy]])
            return cv2.warpAffine(img_b, m, (img_b.shape[1], img_b.shape[0]),
                                  borderValue=255), (dx, dy)
    except cv2.error:
        pass
    return img_b, (0.0, 0.0)


def compare_image(page_a, page_b, dpi, tol, min_area):
    a = render_gray(page_a, dpi)
    b = render_gray(page_b, dpi)
    h, w = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])
    a = cv2.copyMakeBorder(a, 0, h - a.shape[0], 0, w - a.shape[1], cv2.BORDER_CONSTANT, value=255)
    b = cv2.copyMakeBorder(b, 0, h - b.shape[0], 0, w - b.shape[1], cv2.BORDER_CONSTANT, value=255)
    b, shift = align(b, a)

    ink_a = a < 180
    ink_b = b < 180
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * tol + 1, 2 * tol + 1))
    near_a = cv2.dilate(ink_a.astype(np.uint8), k) > 0
    near_b = cv2.dilate(ink_b.astype(np.uint8), k) > 0
    removed = ink_a & ~near_b   # chi co o ban cu
    added = ink_b & ~near_a     # chi co o ban moi

    # Anh chong mau
    over = np.full((h, w, 3), 255, np.uint8)
    same = ink_a | ink_b
    over[same] = (200, 200, 200)
    over[ink_a & ink_b] = (120, 120, 120)
    over[removed] = (0, 0, 230)    # BGR: do
    over[added] = (0, 170, 0)      # xanh la

    # Gom thanh cac vung thay doi
    changed = (removed | added).astype(np.uint8)
    grow = int(dpi / 8)  # ~3 mm
    blob = cv2.dilate(changed, cv2.getStructuringElement(cv2.MORPH_RECT, (grow, grow)))
    n, _, stats, _ = cv2.connectedComponentsWithStats(blob)
    boxes = []
    for i in range(1, n):
        x, y, bw, bh, _ = stats[i]
        if changed[y:y + bh, x:x + bw].sum() >= min_area:
            boxes.append((x, y, bw, bh))
    for (x, y, bw, bh) in boxes:
        cv2.rectangle(over, (x - 4, y - 4), (x + bw + 4, y + bh + 4), (255, 0, 255), 2)
    return over, boxes, shift


# ------------------------------------------------------------------ chuong trinh chinh

def img_to_b64(img, max_w=2000):
    if img.shape[1] > max_w:
        s = max_w / img.shape[1]
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", img)
    return base64.b64encode(buf.tobytes()).decode()


def run(old_pdf, new_pdf, out_dir=None, dpi=150, tol=2, min_area=30, log=print):
    da, db = pymupdf.open(old_pdf), pymupdf.open(new_pdf)
    name_a, name_b = os.path.basename(old_pdf), os.path.basename(new_pdf)
    out_dir = out_dir or os.path.dirname(os.path.abspath(new_pdf))
    os.makedirs(out_dir, exist_ok=True)
    base = f"SoSanh_{os.path.splitext(name_a)[0]}_vs_{os.path.splitext(name_b)[0]}"

    marked = pymupdf.open(new_pdf)
    pages = []
    n = max(len(da), len(db))
    for i in range(n):
        log(f"Trang {i + 1}/{n} ...")
        if i >= len(da) or i >= len(db):
            pages.append(dict(no=i + 1, missing="ban cu" if i >= len(da) else "ban moi"))
            continue
        tchg, rem, add = compare_text(da[i], db[i])
        over, boxes, shift = compare_image(da[i], db[i], dpi, tol, min_area)
        # Khoanh vung tren PDF ban moi
        s = 72.0 / dpi
        for (x, y, bw, bh) in boxes:
            r = pymupdf.Rect((x - 6) * s, (y - 6) * s, (x + bw + 6) * s, (y + bh + 6) * s)
            a = marked[i].add_rect_annot(r)
            a.set_colors(stroke=(1, 0, 0))
            a.set_border(width=1.2)
            a.set_info(title="So sanh", content=f"Thay doi so voi {name_a}")
            a.update()
        pages.append(dict(no=i + 1, table=tchg, removed=rem, added=add,
                          boxes=len(boxes), shift=shift, img=img_to_b64(over)))

    pdf_out = os.path.join(out_dir, base + "_khoanh_vung.pdf")
    marked.save(pdf_out, garbage=3, deflate=True)
    html_out = os.path.join(out_dir, base + ".html")
    with open(html_out, "w", encoding="utf-8") as f:
        f.write(build_html(name_a, name_b, pages))
    log(f"Xong.\n  Bao cao : {html_out}\n  PDF     : {pdf_out}")
    return html_out, pdf_out, pages


def build_html(name_a, name_b, pages):
    e = html.escape
    tot_t = sum(len(p.get("table", [])) for p in pages)
    tot_b = sum(p.get("boxes", 0) for p in pages)
    out = [f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">
<title>So sánh {e(name_a)} ↔ {e(name_b)}</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#222;max-width:1400px}}
h1{{font-size:22px}} h2{{font-size:18px;border-top:1px solid #ddd;padding-top:16px}}
table{{border-collapse:collapse;margin:8px 0}} td,th{{border:1px solid #ccc;padding:4px 8px;font-size:13px;text-align:left}}
th{{background:#f3f3f3}} .SUA{{color:#b36b00}} .XOA{{color:#c00}} .THEM{{color:#080}}
.rm{{background:#fdd;padding:1px 4px;margin:2px;display:inline-block}}
.ad{{background:#dfd;padding:1px 4px;margin:2px;display:inline-block}}
img{{width:100%;border:1px solid #ccc}} .ok{{color:#080}} .legend span{{padding:2px 8px;margin-right:8px}}
summary{{cursor:pointer;color:#555}}
</style></head><body>
<h1>So sánh bản vẽ: <span style="color:#c00">{e(name_a)}</span> (cũ) ↔ <span style="color:#080">{e(name_b)}</span> (mới)</h1>
<p>Tổng: <b>{tot_t}</b> dòng bảng thay đổi, <b>{tot_b}</b> vùng hình thay đổi trên {len(pages)} trang.</p>
<p class="legend"><span style="background:#e60000;color:#fff">ĐỎ = chỉ có ở bản cũ (bị xóa)</span>
<span style="background:#00aa00;color:#fff">XANH = chỉ có ở bản mới (thêm vào)</span>
<span style="background:#777;color:#fff">XÁM = giống nhau</span>
<span style="border:2px solid #f0f">Khung tím = vùng thay đổi</span></p>"""]
    for p in pages:
        out.append(f"<h2>Trang {p['no']}</h2>")
        if "missing" in p:
            out.append(f"<p class='XOA'>Trang này không có trong {p['missing']}.</p>")
            continue
        if p["table"]:
            out.append("<table><tr><th>Ký hiệu</th><th>Kiểu</th><th>Chi tiết</th></tr>")
            for k, kind, det in p["table"]:
                lbl = {"SUA": "Sửa", "XOA": "Xóa", "THEM": "Thêm"}[kind]
                out.append(f"<tr><td>{e(k)}</td><td class='{kind}'>{lbl}</td><td>{e(det)}</td></tr>")
            out.append("</table>")
        if p["removed"] or p["added"]:
            out.append("<p>Chữ / số khác: "
                       + "".join(f"<span class='rm'>− {e(w)}</span>" for w in p["removed"])
                       + "".join(f"<span class='ad'>+ {e(w)}</span>" for w in p["added"]) + "</p>")
        if not (p["table"] or p["removed"] or p["added"] or p["boxes"]):
            out.append("<p class='ok'>Không thấy khác biệt.</p>")
        else:
            out.append(f"<p>{p['boxes']} vùng hình thay đổi"
                       + (f" (đã bù lệch {p['shift'][0]:.1f}, {p['shift'][1]:.1f} px)"
                          if any(abs(v) > 0.5 for v in p["shift"]) else "") + "</p>")
        out.append(f"<details open><summary>Ảnh chồng trang {p['no']}</summary>"
                   f"<img src='data:image/png;base64,{p['img']}'></details>")
    out.append("</body></html>")
    return "\n".join(out)


def gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import webbrowser

    root = tk.Tk()
    root.title("So sánh bản vẽ PDF")
    va, vb = tk.StringVar(), tk.StringVar()

    def pick(var):
        p = filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")])
        if p:
            var.set(p)

    for r, (lbl, var) in enumerate([("Bản CŨ:", va), ("Bản MỚI:", vb)]):
        tk.Label(root, text=lbl).grid(row=r, column=0, sticky="w", padx=6, pady=4)
        tk.Entry(root, textvariable=var, width=70).grid(row=r, column=1, padx=6)
        tk.Button(root, text="Chọn...", command=lambda v=var: pick(v)).grid(row=r, column=2, padx=6)
    status = tk.Label(root, text="", anchor="w")
    status.grid(row=3, column=0, columnspan=3, sticky="we", padx=6, pady=4)

    def go():
        if not (va.get() and vb.get()):
            messagebox.showwarning("Thiếu file", "Chọn đủ 2 file PDF.")
            return
        def log(msg):
            status.config(text=msg.splitlines()[0]); root.update()
        try:
            h, p, _ = run(va.get(), vb.get(), log=log)
            status.config(text=f"Xong: {h}")
            from pathlib import Path
            webbrowser.open(Path(h).resolve().as_uri())
        except Exception as ex:
            messagebox.showerror("Lỗi", str(ex))

    tk.Button(root, text="SO SÁNH", bg="#2b6", fg="white", command=go).grid(row=2, column=1, pady=8)
    root.mainloop()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        gui()
        sys.exit()
    ap = argparse.ArgumentParser(description="So sanh 2 ban ve PDF")
    ap.add_argument("old_pdf"); ap.add_argument("new_pdf")
    ap.add_argument("--out", default=None)
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--tol", type=int, default=2)
    ap.add_argument("--min-area", type=int, default=30)
    a = ap.parse_args()
    run(a.old_pdf, a.new_pdf, a.out, a.dpi, a.tol, a.min_area)
