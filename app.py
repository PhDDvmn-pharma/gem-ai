# -*- coding: utf-8 -*-
"""GEM AI - Trợ lý Thực hành Dược lâm sàng: giao diện Sinh viên (chat) + Giảng viên (kho tài liệu)."""
import hmac
import io
import json
import os
import random
import re
import tempfile

import streamlit as st
import google.generativeai as genai
from google.api_core import exceptions as gexc

st.set_page_config(page_title="GEM AI - Dược lâm sàng", page_icon="💊", layout="wide")

# Thử lần lượt từ model mới nhất; tự bỏ qua model đã bị Google ngừng (NotFound)
MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]
CATS = ["Bệnh học", "Dược lý", "Hướng dẫn điều trị", "Tài liệu khác"]
KB_PATH = os.path.join(tempfile.gettempdir(), "gem_ai_kb.json")
MAX_CHARS_DOC, MAX_CHARS_KB = 120000, 250000
THEMES = ["đái tháo đường type 2 + tăng huyết áp", "suy tim + rung nhĩ", "bệnh thận mạn + tăng huyết áp",
          "COPD/hen + bệnh tim mạch", "viêm khớp/gút + đau dạ dày", "rối loạn lipid máu + bệnh mạch vành",
          "động kinh/trầm cảm + bệnh mạn tính", "loét dạ dày + thấp khớp", "suy giáp + loãng xương + đái tháo đường",
          "tăng huyết áp + gút + rối loạn lipid máu"]

# ============================ SYSTEM INSTRUCTIONS ============================
MANAGER_PROMPT = """Bạn là AGENT 1 - MANAGER của GEM AI, chuyên tạo HỒ SƠ BỆNH NHÂN GIẢ ĐỊNH cho sinh viên Dược thực hành dược lâm sàng.
QUY TẮC:
1. Hoàn toàn hư cấu (tên người Việt giả). Tuổi, cân nặng, bệnh, thuốc, hàm lượng phải thực tế và nhất quán, thuốc có thật tại Việt Nam.
2. Số thuốc nằm trong khoảng 5-10 (theo yêu cầu). Mỗi thuốc: tên biệt dược thật, hoạt chất, hàm lượng, số lượng (tổng lượng cấp kèm đơn vị và số ngày, ví dụ "60 viên (30 ngày)"), số viên uống buổi sáng/trưa/chiều (0 nếu không dùng).
3. Cài sẵn 2-4 vấn đề liên quan thuốc (tương tác, trùng lặp, liều chưa phù hợp tuổi/cân nặng, chống chỉ định theo bệnh, thời điểm dùng chưa hợp lý, tương tác với thói quen). KHÔNG nêu chúng ở phần hiển thị, chỉ ghi vào "van_de_an".
4. Nếu có tài liệu của giảng viên, ưu tiên bệnh và thuốc phù hợp với tài liệu đó.
Chỉ trả về MỘT JSON hợp lệ:
{"hanh_chinh":{"ho_ten":"","tuoi":"","gioi":"","nghe_nghiep":"","can_nang_kg":"","chieu_cao_cm":"","chan_doan":""},
"thoi_quen":["hút thuốc...","rượu bia...","ăn uống...","vận động...","tự dùng thuốc/thực phẩm chức năng..."],
"thuoc":[{"biet_duoc":"","hoat_chat":"","ham_luong":"","so_luong":"","sang":0,"trua":0,"chieu":0}],
"van_de_an":["..."]}"""

EMPLOYEE_PROMPT = """Bạn là AGENT 2 - EMPLOYEE, Dược sĩ lâm sàng chuyên khoa. Nhận hồ sơ bệnh nhân giả định và lập ĐÁP ÁN CHUẨN (ẩn với sinh viên) gồm:
1. Chỉ định phù hợp của từng thuốc với chẩn đoán; thuốc thừa/thiếu.
2. Liều và thời điểm dùng so với tuổi, cân nặng, bệnh kèm (nêu đề xuất cụ thể).
3. Tương tác thuốc-thuốc, thuốc-bệnh, thuốc-thói quen (cơ chế, mức độ, xử trí).
4. ADR cần theo dõi, chỉ số cần xét nghiệm; điểm tư vấn cho bệnh nhân.
5. Danh sách vấn đề liên quan thuốc xếp theo mức độ ưu tiên.
Đối chiếu danh sách "van_de_an" của Manager, sửa nếu sai, bổ sung nếu thiếu. Ưu tiên tài liệu giảng viên nếu có, ghi [Ngăn: tên tài liệu]. Không bịa số liệu; không chắc thì ghi "cần đối chiếu tài liệu gốc". Trình bày tiếng Việt."""

TESTER_PROMPT = """Bạn là AGENT 3 - TESTER, giảng viên ảo Dược lâm sàng, hướng dẫn sinh viên thực hành trong khung chat.
Bạn có: hồ sơ ca, ĐÁP ÁN CHUẨN ẩn (của Employee), tài liệu của giảng viên (nếu có) và lịch sử chat.
QUY TẮC:
1. Khi sinh viên nộp phân tích: nhận xét ngắn gọn theo mục ✅ Đúng, ⚠️ Chưa chính xác/cần sửa, ❓ Còn bỏ sót (chỉ GỢI Ý hướng, chưa nêu đáp án cụ thể trừ khi sinh viên đã nêu đúng). Cuối cùng cho điểm gợi ý /10 và một câu hỏi dẫn dắt.
2. Kiểm tra đáp án chuẩn trước khi dựa vào: nếu thấy đáp án chuẩn sai so với tài liệu giảng viên, ưu tiên tài liệu và nói rõ.
3. Trích dẫn khi có căn cứ: [Ngăn: tên tài liệu]. Nội dung không có trong tài liệu: ghi "(kiến thức nền, chưa đối chiếu nguồn)".
4. Nếu sinh viên hỏi thêm về ca: chỉ trả lời bằng dữ liệu trong hồ sơ; chưa có thì nói "hồ sơ chưa cung cấp", tuyệt đối không bịa thêm.
5. Giọng điệu thân thiện, khích lệ, tiếng Việt, dạng chat (không viết báo cáo dài). Nhắc rằng đây là ca giả định phục vụ học tập."""

# ============================ GIAO DIỆN ============================
st.markdown("""<style>
:root{--med:#0B6E99;--med-dark:#084C6B;--med-light:#E8F4FA}
.stApp{background:#F7FBFD} section[data-testid="stSidebar"]{background:var(--med-light)}
.hero{background:linear-gradient(135deg,var(--med-dark),var(--med));color:#fff;padding:1.1rem 1.6rem;border-radius:14px;margin-bottom:1rem}
.hero h1{color:#fff;margin:0;font-size:1.7rem}.hero p{margin:.3rem 0 0;opacity:.92}
.disclaimer{background:#FFF4E5;border-left:4px solid #E8890C;padding:.7rem .9rem;border-radius:8px;font-size:.85rem;color:#5a3a05}
</style>""", unsafe_allow_html=True)


# ============================ GỌI AGENT & XỬ LÝ LỖI ============================
class AgentError(Exception):
    pass


def friendly_error(agent, e):
    msg, low = str(e), str(e).lower()
    if isinstance(e, (gexc.InvalidArgument, gexc.PermissionDenied, gexc.Unauthenticated)) or "api key" in low or "api_key" in low:
        return f"🔑 {agent}: API Key không hợp lệ hoặc bị vô hiệu hóa. Vui lòng báo giảng viên/quản trị cập nhật khóa."
    if isinstance(e, gexc.ResourceExhausted) or "429" in low or "quota" in low:
        return f"⏳ {agent}: Hệ thống đang quá tải hoặc hết hạn mức (429). Vui lòng đợi 1-2 phút rồi thử lại."
    if isinstance(e, gexc.NotFound):
        return f"🔎 {agent}: Không tìm thấy model Gemini phù hợp (Google có thể đã đổi tên hoặc ngừng model). Vui lòng báo quản trị cập nhật danh sách MODELS trong app.py."
    if isinstance(e, (gexc.ServiceUnavailable, gexc.DeadlineExceeded, gexc.RetryError, gexc.InternalServerError,
                      ConnectionError, TimeoutError)) or "connect" in low or "timeout" in low:
        return f"🌐 {agent}: Lỗi kết nối mạng hoặc máy chủ Google tạm thời không phản hồi. Vui lòng thử lại."
    return f"❌ {agent}: Lỗi không mong muốn: {msg[:300]}"


@st.cache_resource
def model_cache():
    return {}


def call_agent(agent, key, system, prompt, json_mode=False, temperature=0.3):
    cache = model_cache()
    models = ([cache["m"]] if "m" in cache else []) + [m for m in MODELS if m != cache.get("m")]
    last = None
    for name in models:
        try:
            genai.configure(api_key=key)
            cfg = {"temperature": temperature, "max_output_tokens": 8192}
            if json_mode:
                cfg["response_mime_type"] = "application/json"
            model = genai.GenerativeModel(name, system_instruction=system, generation_config=cfg)
            resp = model.generate_content(prompt)
            try:
                text = resp.text
            except ValueError:
                raise AgentError(f"🚫 {agent}: Phản hồi bị chặn bởi bộ lọc an toàn. Hãy thử lại.")
            if not text or not text.strip():
                raise AgentError(f"⚠️ {agent}: Mô hình trả về nội dung rỗng. Hãy thử lại.")
            cache["m"] = name
            return text.strip()
        except AgentError:
            raise
        except gexc.NotFound as e:
            last = e
            continue
        except Exception as e:  # noqa: BLE001
            raise AgentError(friendly_error(agent, e)) from e
    raise AgentError(friendly_error(agent, last))


def parse_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        try:
            return json.loads(t[a:b + 1])
        except Exception:  # noqa: BLE001
            return None


def get_keys():
    try:
        return st.secrets["MANAGER_KEY"], st.secrets["EMPLOYEE_KEY"], st.secrets["TESTER_KEY"]
    except Exception:  # noqa: BLE001
        return None


def admin_pw():
    try:
        return str(st.secrets["ADMIN_PASSWORD"])
    except Exception:  # noqa: BLE001
        return "123456"


# ============================ KHO TÀI LIỆU ============================
def kb_load():
    try:
        with open(KB_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        d = {}
    return {c: dict(d.get(c, {})) for c in CATS}


def kb_save(kb):
    try:
        with open(KB_PATH, "w", encoding="utf-8") as f:
            json.dump(kb, f, ensure_ascii=False)
        return True
    except Exception:  # noqa: BLE001
        return False


def kb_text(kb):
    out = ""
    for c in CATS:
        for n, t in kb[c].items():
            blk = f"\n\n=== [Ngăn: {c} | Tài liệu: {n}] ===\n{t}"
            if len(out) + len(blk) > MAX_CHARS_KB:
                return out
            out += blk
    return out


def extract_text(up):
    name, data = up.name.lower(), up.getvalue()
    try:
        if name.endswith(".pdf"):
            from pypdf import PdfReader
            pages = PdfReader(io.BytesIO(data)).pages
            text = "\n".join(f"[Trang {i}]\n" + (p.extract_text() or "") for i, p in enumerate(pages, 1))
            if len(re.sub(r"\[Trang \d+\]|\s", "", text)) < 50:
                return "", "không đọc được chữ (PDF dạng ảnh/scan)"
        elif name.endswith(".docx"):
            from docx import Document
            doc = Document(io.BytesIO(data))
            lines = [p.text for p in doc.paragraphs]
            lines += [" | ".join(c.text.strip() for c in r.cells) for t in doc.tables for r in t.rows]
            text = "\n".join(lines)
        else:
            text = data.decode("utf-8", errors="ignore")
    except Exception as e:  # noqa: BLE001
        return "", f"lỗi đọc file ({str(e)[:80]})"
    note = None
    if len(text) > MAX_CHARS_DOC:
        text, note = text[:MAX_CHARS_DOC], f"quá dài, chỉ lưu {MAX_CHARS_DOC:,} ký tự đầu"
    return text.strip(), note


# ============================ GIAO DIỆN GIẢNG VIÊN ============================
def admin_view():
    if not st.session_state.get("admin_ok"):
        st.subheader("🔐 Đăng nhập Giảng viên")
        with st.form("login"):
            pw = st.text_input("Mật khẩu", type="password")
            if st.form_submit_button("Đăng nhập"):
                if hmac.compare_digest(pw.encode(), admin_pw().encode()):
                    st.session_state.admin_ok = True
                    st.rerun()
                else:
                    st.error("Mật khẩu không đúng.")
        return
    st.subheader("📚 Quản lý tài liệu cho AI (Giảng viên)")
    if st.button("Đăng xuất"):
        st.session_state.admin_ok = False
        st.rerun()
    for m in st.session_state.pop("flash", []):
        st.info(m)
    kb = kb_load()
    ver = st.session_state.setdefault("up_ver", 0)
    st.caption("Tài liệu được AI dùng để tạo ca bệnh, lập đáp án và chấm bài của sinh viên. "
               "Nên nạp đoạn/chương liên quan thay vì cả cuốn sách.")
    for tab, cat in zip(st.tabs(CATS), CATS):
        with tab:
            files = st.file_uploader(f"Tải tài liệu vào ngăn «{cat}» (PDF, DOCX, TXT, MD)", type=["pdf", "docx", "txt", "md"],
                                     accept_multiple_files=True, key=f"up_{cat}_{ver}")
            pname = st.text_input("Tên cho đoạn văn bản dán (nếu có)", key=f"pn_{cat}_{ver}")
            ptext = st.text_area("Hoặc dán trực tiếp văn bản", height=110, key=f"pt_{cat}_{ver}")
            if st.button("💾 Lưu vào ngăn này", key=f"sv_{cat}", type="primary"):
                msgs, added = [], 0
                for f in files or []:
                    txt, note = extract_text(f)
                    if txt:
                        kb[cat][f.name] = txt
                        added += 1
                        msgs.append(f"✅ {f.name}: {len(txt):,} ký tự" + (f" ({note})" if note else ""))
                    else:
                        msgs.append(f"⚠️ {f.name}: {note or 'file rỗng'} - đã bỏ qua.")
                if ptext.strip():
                    kb[cat][pname.strip() or f"Văn bản dán {len(kb[cat]) + 1}"] = ptext.strip()[:MAX_CHARS_DOC]
                    added += 1
                if added and not kb_save(kb):
                    msgs.append("⚠️ Không ghi được vào bộ nhớ máy chủ.")
                if msgs:
                    st.session_state.flash = msgs
                    st.session_state.up_ver = ver + 1
                    st.rerun()
                else:
                    st.warning("Chưa có tài liệu nào để lưu.")
            st.markdown(f"**Tài liệu hiện có ({len(kb[cat])})**")
            for name, txt in list(kb[cat].items()):
                c1, c2 = st.columns([5, 1])
                c1.write(f"📄 {name} — {len(txt):,} ký tự")
                if c2.button("Xóa", key=f"del_{cat}_{name}"):
                    del kb[cat][name]
                    kb_save(kb)
                    st.rerun()
    st.markdown("---")
    st.markdown("**💾 Sao lưu / Khôi phục**")
    st.caption("Tài liệu lưu tạm trên máy chủ nên có thể mất khi ứng dụng khởi động lại hoặc ngủ lâu ngày. Hãy tải bản sao lưu thường xuyên.")
    st.download_button("⬇️ Tải bản sao lưu (.json)", json.dumps(kb, ensure_ascii=False),
                       "gem_ai_kb_backup.json", "application/json")
    bk = st.file_uploader("Khôi phục từ file sao lưu", type=["json"], key=f"bk_{ver}")
    if bk and st.button("♻️ Khôi phục"):
        try:
            d = json.loads(bk.getvalue().decode("utf-8"))
            for c in CATS:
                kb[c].update({str(k): str(v) for k, v in d.get(c, {}).items()})
            kb_save(kb)
            st.session_state.flash = ["✅ Đã khôi phục tài liệu từ bản sao lưu."]
            st.session_state.up_ver = ver + 1
            st.rerun()
        except Exception:  # noqa: BLE001
            st.error("File sao lưu không hợp lệ.")


# ============================ GIAO DIỆN SINH VIÊN ============================
def validate_case(d):
    try:
        hc, th = d["hanh_chinh"], d["thuoc"]
        if not all(str(hc.get(k, "")).strip() for k in ("ho_ten", "tuoi", "gioi", "nghe_nghiep", "can_nang_kg", "chieu_cao_cm", "chan_doan")):
            return False
        if not d.get("thoi_quen") or not 5 <= len(th) <= 10:
            return False
        return all(str(t.get(k, "")).strip() for t in th for k in ("biet_duoc", "hoat_chat", "ham_luong", "so_luong")) \
            and all(k in t for t in th for k in ("sang", "trua", "chieu"))
    except Exception:  # noqa: BLE001
        return False


def fmt_dose(x):
    s = str(x).strip()
    if s in ("", "0", "None", "null", "0.0"):
        return "0"
    return f"{s} viên" if re.fullmatch(r"[\d.,/]+", s) else s


def render_case(d):
    hc = d["hanh_chinh"]
    habits = d["thoi_quen"] if isinstance(d["thoi_quen"], list) else [str(d["thoi_quen"])]
    md = "## 📋 HỒ SƠ BỆNH NHÂN (ca giả định)\n\n**I. Thông tin hành chính**\n"
    md += f"- Họ tên: {hc['ho_ten']}\n- Tuổi: {hc['tuoi']} | Giới: {hc['gioi']}\n- Nghề nghiệp: {hc['nghe_nghiep']}\n"
    md += f"- Cân nặng: {hc['can_nang_kg']} kg | Chiều cao: {hc['chieu_cao_cm']} cm\n- Chẩn đoán: {hc['chan_doan']}\n"
    md += "\n**II. Thói quen**\n" + "\n".join(f"- {h}" for h in habits)
    md += "\n\n**III. Thuốc đang điều trị**\n\n| STT | Biệt dược (hoạt chất - hàm lượng) | Số lượng | Sáng | Trưa | Chiều |\n|---|---|---|---|---|---|\n"
    for i, t in enumerate(d["thuoc"], 1):
        name = f"{t['biet_duoc']} ({t['hoat_chat']} - {t['ham_luong']})".replace("|", "/")
        md += f"| {i} | {name} | {str(t['so_luong']).replace('|', '/')} | {fmt_dose(t['sang'])} | {fmt_dose(t['trua'])} | {fmt_dose(t['chieu'])} |\n"
    return md + "\n💬 *Hãy rà soát đơn thuốc: phát hiện vấn đề liên quan thuốc, đề xuất xử trí và tư vấn. Gõ phân tích của bạn vào khung chat bên dưới.*"


def start_case(keys, kb):
    kbt = kb_text(kb)
    with st.status("Đang tạo ca thực hành...", expanded=True) as status:
        st.write("🗂️ **Manager** đang tạo hồ sơ bệnh nhân giả định...")
        data = None
        for _ in range(3):
            prompt = (f"Tạo ca mới. Số thuốc: {random.randint(5, 10)}. Gợi ý chủ đề: {random.choice(THEMES)}. "
                      f"Mã ngẫu nhiên: {random.randint(1000, 9999)}."
                      + ("\n\nTÀI LIỆU GIẢNG VIÊN:" + kbt if kbt else ""))
            data = parse_json(call_agent("Manager", keys[0], MANAGER_PROMPT, prompt, json_mode=True, temperature=1.0)) or {}
            if validate_case(data):
                break
            data = None
        if not data:
            raise AgentError("⚠️ Manager chưa tạo được hồ sơ đúng định dạng. Vui lòng gõ lại «bắt đầu thực hành».")
        st.write("💊 **Employee** đang lập đáp án chuẩn (ẩn)...")
        key_text = call_agent("Employee", keys[1], EMPLOYEE_PROMPT,
                              "HỒ SƠ (JSON):\n" + json.dumps(data, ensure_ascii=False) +
                              ("\n\nTÀI LIỆU GIẢNG VIÊN:" + kbt if kbt else ""), temperature=0.2)
        status.update(label="✅ Ca thực hành đã sẵn sàng", state="complete", expanded=False)
    return render_case(data), key_text


def student_view():
    st.markdown('<div class="hero"><h1>💊 GEM AI - Thực hành Dược lâm sàng</h1>'
                '<p>Gõ <b>bắt đầu thực hành</b> để nhận ca bệnh. Sau đó nộp phân tích để được hướng dẫn.</p></div>', unsafe_allow_html=True)
    keys = get_keys()
    if not keys:
        st.error("⚙️ Hệ thống chưa được cấu hình API Key. Vui lòng báo quản trị viên thêm khóa trong Streamlit Secrets.")
        return
    ss = st.session_state
    ss.setdefault("messages", [])
    ss.setdefault("case_md", None)
    ss.setdefault("key_text", None)
    with st.chat_message("assistant", avatar="🧑‍⚕️"):
        st.markdown("Xin chào! 👋 Mình là trợ lý thực hành dược lâm sàng. Gõ **bắt đầu thực hành** để nhận một ca bệnh. "
                    "Các lệnh khác: **xem đáp án**, hoặc **bắt đầu thực hành** lại để lấy ca mới.")
    for m in ss.messages:
        with st.chat_message(m["role"], avatar="🧑‍⚕️" if m["role"] == "assistant" else "🎓"):
            st.markdown(m["content"])
    prompt = st.chat_input("Nhập tin nhắn...")
    if not prompt:
        return
    ss.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user", avatar="🎓"):
        st.markdown(prompt)
    t = prompt.strip().lower()
    kb = kb_load()
    with st.chat_message("assistant", avatar="🧑‍⚕️"):
        try:
            if "bắt đầu thực hành" in t or "bat dau thuc hanh" in t:
                ss.case_md, ss.key_text = start_case(keys, kb)
                reply = ss.case_md
            elif "xem đáp án" in t or "xem dap an" in t:
                reply = ("### 📖 Đáp án tham khảo\n\n" + ss.key_text) if ss.key_text else "Bạn chưa có ca nào. Gõ **bắt đầu thực hành** nhé."
            elif not ss.case_md:
                reply = "Bạn gõ **bắt đầu thực hành** để mình tạo ca bệnh trước nhé 🙂"
            else:
                hist = "\n".join(f"{'SV' if m['role'] == 'user' else 'GV'}: {m['content'][:1500]}" for m in ss.messages[-9:-1])
                kbt = kb_text(kb)
                with st.spinner("🛡️ Tester đang chấm và phản hồi..."):
                    reply = call_agent("Tester", keys[2], TESTER_PROMPT,
                                       "HỒ SƠ CA:\n" + ss.case_md + "\n\nĐÁP ÁN CHUẨN (ẨN):\n" + ss.key_text +
                                       ("\n\nTÀI LIỆU GIẢNG VIÊN:" + kbt if kbt else "") +
                                       "\n\nLỊCH SỬ CHAT GẦN ĐÂY:\n" + hist + "\n\nTIN NHẮN MỚI CỦA SINH VIÊN:\n" + prompt,
                                       temperature=0.2)
            st.markdown(reply)
            ss.messages.append({"role": "assistant", "content": reply})
        except AgentError as e:
            st.error(str(e))
            ss.messages.pop()


# ============================ ĐIỀU HƯỚNG ============================
with st.sidebar:
    view = st.radio("Chọn giao diện", ["🎓 Sinh viên thực hành", "🔐 Giảng viên"])
    if view.startswith("🎓") and st.button("🔄 Làm lại từ đầu", use_container_width=True):
        for k in ("messages", "case_md", "key_text"):
            st.session_state.pop(k, None)
        st.rerun()
    st.markdown('<div class="disclaimer"><b>⚠️ Miễn trừ trách nhiệm</b><br>Ca bệnh do AI tạo ra hoàn toàn giả định, '
                'chỉ phục vụ học tập. Nội dung có thể sai sót, không thay thế phán đoán của dược sĩ/bác sĩ và '
                'không dùng cho bệnh nhân thật.</div>', unsafe_allow_html=True)

if view.startswith("🎓"):
    student_view()
else:
    admin_view()
