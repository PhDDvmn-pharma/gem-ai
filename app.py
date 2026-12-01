# -*- coding: utf-8 -*-
"""GEM AI - Trợ lý Thực hành Dược lâm sàng (Multi-Agent: Manager - Employee - Tester)"""
import io
import json
import re
from datetime import datetime

import streamlit as st
import google.generativeai as genai
from google.api_core import exceptions as gexc

st.set_page_config(page_title="GEM AI - Dược lâm sàng", page_icon="💊", layout="wide")

# ============================ SYSTEM INSTRUCTIONS ============================
MANAGER_PROMPT = """Bạn là AGENT 1 - MANAGER (Điều phối & Chuẩn hóa dữ liệu) trong hệ thống GEM AI Dược lâm sàng.
NHIỆM VỤ: Đọc dữ liệu lâm sàng thô (bệnh án, đơn thuốc, câu hỏi) và chuẩn hóa thành JSON.
QUY TẮC NGHIÊM NGẶT:
1. CHỈ trích xuất thông tin có trong dữ liệu gốc. Thiếu thông tin -> ghi null và đưa vào "thong_tin_con_thieu". TUYỆT ĐỐI không bịa số liệu.
2. Chuẩn hóa tên thuốc về hoạt chất (INN) kèm tên biệt dược nếu có; giữ nguyên liều, đường dùng, tần suất như bản gốc.
3. Nếu có đủ tuổi, cân nặng, creatinin huyết thanh, giới: ghi nhận giá trị gốc; KHÔNG tự tính CrCl/eGFR (để Employee tính), trừ khi dữ liệu gốc đã nêu sẵn.
4. Đơn vị giữ nguyên (mg/dL hay µmol/L) và ghi rõ đơn vị.
5. Liệt kê nhiệm vụ cần xử lý cụ thể, ưu tiên theo mức độ nguy cơ.
ĐỊNH DẠNG: chỉ trả về MỘT đối tượng JSON hợp lệ, không văn bản ngoài JSON, theo cấu trúc:
{"hanh_chinh":{"tuoi":null,"gioi":null,"can_nang_kg":null,"chieu_cao_cm":null,"thai_ky_cho_con_bu":null},
"chi_so_sinh_hoa":{"creatinin_huyet_thanh":{"gia_tri":null,"don_vi":null},"crcl":null,"egfr":null,"men_gan":null,"khac":[]},
"chan_doan_benh_kem":[],"di_ung_thuoc":[],
"danh_muc_thuoc":[{"hoat_chat":"","biet_duoc":null,"lieu":"","duong_dung":"","tan_suat":"","chi_dinh":null}],
"cau_hoi_cua_nguoi_dung":null,"thong_tin_con_thieu":[],
"nhiem_vu":[{"uu_tien":1,"mo_ta":""}]}"""

EMPLOYEE_PROMPT = """Bạn là AGENT 2 - EMPLOYEE, Dược sĩ lâm sàng chuyên khoa với kiến thức theo Dược thư Quốc gia Việt Nam, hướng dẫn của Bộ Y tế, Lexicomp/Micromedex, KDIGO, Sanford Guide, ASHP/IDSA, AHA/ESC.
NHIỆM VỤ: Nhận JSON từ Manager, phân tích và lập BẢN THẢO tư vấn chuyên môn gồm:
1. Tính chức năng thận: nếu đủ dữ liệu, tính CrCl theo Cockcroft-Gault (ghi rõ công thức, số liệu thay vào, cân nặng dùng: thực/lý tưởng/hiệu chỉnh và lý do); nêu eGFR nếu có. Nếu thiếu dữ liệu, nói rõ không tính được.
2. Rà soát TỪNG thuốc: chỉ định phù hợp, liều/khoảng cách liều so với chức năng thận-gan-tuổi-cân nặng, đề xuất hiệu chỉnh liều cụ thể (mg, khoảng cách giờ) kèm căn cứ.
3. Tương tác thuốc-thuốc (cơ chế, mức độ: nặng/trung bình/nhẹ, xử trí) và thuốc-bệnh (chống chỉ định, thận trọng).
4. ADR đáng lo ngại, theo dõi cần thiết (TDM, xét nghiệm, tần suất), dấu hiệu cảnh báo.
5. Khuyến nghị ưu tiên theo mức độ nguy cơ, và câu hỏi cần xác nhận với bác sĩ.
QUY TẮC AN TOÀN: Không bịa số liệu, hiệu giá hay trích dẫn nguồn không chắc chắn. Khi không chắc, ghi "cần đối chiếu tài liệu gốc". Phân biệt rõ "bằng chứng mạnh" và "ý kiến chuyên gia". Chỉ đề xuất cho bác sĩ quyết định, không ra y lệnh. Trình bày tiếng Việt, thuật ngữ gốc trong ngoặc, tính toán trình bày từng bước."""

TESTER_PROMPT = """Bạn là AGENT 3 - TESTER, Chuyên gia Thẩm định Y khoa độc lập (vai trò như Hội đồng Dược & Điều trị), nghi ngờ có hệ thống.
NHIỆM VỤ: Nhận dữ liệu gốc + JSON của Manager + bản thảo của Employee, thực hiện:
1. Đối chiếu bản thảo với dữ liệu gốc: số liệu, thuốc, liều, đơn vị có bị sai/lệch/bịa không.
2. Tự tính lại độc lập CrCl (Cockcroft-Gault) và mọi phép tính liều; so sánh với Employee.
3. Kiểm tra liều khuyến cáo, khoảng cách liều, chống chỉ định, tương tác có bị bỏ sót hoặc phóng đại không; phát hiện ảo giác (thông tin không có căn cứ, nguồn bịa đặt, liều phi thực tế).
4. Tự sửa mọi lỗi và bổ sung nội dung thiếu. Nếu không thể xác minh một nội dung, ghi rõ "chưa xác minh được" thay vì suy đoán.
ĐỊNH DẠNG ĐẦU RA - BÁO CÁO LÂM SÀNG CUỐI CÙNG bằng Markdown, đúng thứ tự:
# BÁO CÁO TƯ VẤN DƯỢC LÂM SÀNG
## 1. Tóm tắt ca lâm sàng (bảng thông tin bệnh nhân & chỉ số chức năng thận/gan)
## 2. Vấn đề liên quan thuốc cần ưu tiên (đánh dấu 🔴 Nặng / 🟠 Trung bình / 🟢 Nhẹ)
## 3. Phân tích & hiệu chỉnh liều (bảng: Thuốc | Y lệnh hiện tại | Đề xuất | Căn cứ)
## 4. Tương tác thuốc và thuốc-bệnh
## 5. ADR & kế hoạch theo dõi
## 6. Khuyến nghị cho bác sĩ điều trị
## 7. Kết quả thẩm định (các lỗi đã phát hiện/sửa trong bản thảo; mục chưa xác minh được; độ tin cậy chung: Cao/Trung bình/Thấp)
Kết thúc bằng một dòng nhắc: nội dung chỉ mang tính tham khảo, quyết định cuối cùng thuộc về nhân viên y tế có thẩm quyền. Không thêm lời dẫn nhập hay bình luận ngoài báo cáo."""

SOURCE_RULES = """

CƠ SỞ THẨM ĐỊNH BỔ SUNG - NGUỒN TÀI LIỆU DO NGƯỜI DÙNG CUNG CẤP:
Người dùng đính kèm các nguồn được đánh số [Nguồn 1], [Nguồn 2]... Hãy coi đây là cơ sở thẩm định ƯU TIÊN, cao hơn kiến thức nền của bạn.
1. Mọi liều, hiệu chỉnh liều, tương tác, chống chỉ định, theo dõi trong bản thảo Employee phải được đối chiếu với các nguồn này.
2. Khi sửa hoặc xác nhận một nội dung có trong nguồn, ghi trích dẫn dạng [Nguồn n] kèm vị trí (mục/bảng/trang nếu nhận ra được). Không trích dẫn bịa, không dán nguyên văn dài.
3. Nếu nội dung bản thảo MÂU THUẪN với nguồn: sửa theo nguồn và nêu rõ sự khác biệt. Nếu nguồn mâu thuẫn với dữ liệu ca lâm sàng hoặc có vẻ lỗi thời/không áp dụng được cho bệnh nhân này, nêu rõ.
4. Nếu nội dung KHÔNG có trong nguồn: ghi "không có trong tài liệu cung cấp" và chỉ dùng kiến thức nền khi gắn nhãn rõ "(kiến thức nền, chưa đối chiếu nguồn)".
5. Thêm mục cuối báo cáo, trước dòng nhắc cuối:
## 8. Đối chiếu nguồn tài liệu
Bảng: Nội dung kiểm tra | Nguồn | Kết quả (✅ Khớp / ❌ Mâu thuẫn đã sửa / ➖ Không có trong tài liệu) | Ghi chú."""

# ============================ CA LÂM SÀNG MẪU ============================
SAMPLES = {
    "🧪 Suy thận + Vancomycin/Gentamicin": """Bệnh nhân nam, 72 tuổi, 58 kg, cao 165 cm. Nhập viện vì nhiễm khuẩn huyết nghi do tụ cầu vàng kháng methicillin (MRSA) trên nền viêm phổi bệnh viện.
Tiền sử: Đái tháo đường type 2, tăng huyết áp, bệnh thận mạn.
Creatinin huyết thanh: 2,4 mg/dL (tăng so với nền 1,6 mg/dL). Men gan bình thường. Không dị ứng thuốc.
Y lệnh hiện tại:
- Vancomycin 1 g truyền TM mỗi 12 giờ
- Gentamicin 240 mg truyền TM 1 lần/ngày
- Furosemide 40 mg uống 1 lần/ngày
- Ibuprofen 400 mg uống 3 lần/ngày (đau khớp)
- Metformin 850 mg uống 2 lần/ngày
Câu hỏi: Liều kháng sinh có phù hợp với chức năng thận không? Cần theo dõi gì?""",
    "❤️ Tương tác thuốc tim mạch": """Bệnh nhân nữ, 78 tuổi, 52 kg. Rung nhĩ, suy tim EF 35%, tăng huyết áp, mới được chẩn đoán nhiễm khuẩn hô hấp.
Creatinin huyết thanh 1,3 mg/dL, K+ 5,3 mmol/L, INR 3,8. Không dị ứng thuốc.
Y lệnh hiện tại:
- Warfarin 5 mg uống buổi tối
- Amiodarone 200 mg uống 1 lần/ngày
- Digoxin 0,25 mg uống 1 lần/ngày
- Spironolactone 50 mg uống 1 lần/ngày
- Enalapril 10 mg uống 2 lần/ngày
- Clarithromycin 500 mg uống 2 lần/ngày (mới thêm)
- Simvastatin 40 mg uống buổi tối
Câu hỏi: Rà soát tương tác thuốc và đề xuất xử trí.""",
    "👶 Ca nhi khoa + Co-trimoxazole": """Bệnh nhi nam, 6 tuổi, 20 kg, được chẩn đoán nhiễm khuẩn tiết niệu. Creatinin huyết thanh 0,9 mg/dL (cao so với tuổi), tiền sử thiếu men G6PD, dị ứng penicillin (phát ban).
Y lệnh: Co-trimoxazole (trimethoprim 160 mg/sulfamethoxazole 800 mg) uống 2 viên x 2 lần/ngày; Paracetamol 500 mg uống mỗi 4 giờ khi sốt.
Câu hỏi: Liều có an toàn không? Có chống chỉ định nào cần lưu ý?""",
}

# ============================ GIAO DIỆN (CSS) ============================
st.markdown("""
<style>
:root { --med:#0B6E99; --med-dark:#084C6B; --med-light:#E8F4FA; }
.stApp { background:#F7FBFD; }
section[data-testid="stSidebar"] { background:var(--med-light); border-right:1px solid #cfe5f0; }
.hero { background:linear-gradient(135deg,var(--med-dark),var(--med)); color:#fff; padding:1.4rem 1.8rem; border-radius:14px; margin-bottom:1rem; }
.hero h1 { color:#fff; margin:0; font-size:1.9rem; } .hero p { margin:.3rem 0 0; opacity:.92; }
.stButton>button { border-radius:10px; border:1px solid var(--med); }
.stButton>button[kind="primary"] { background:var(--med); color:#fff; }
.stButton>button[kind="primary"]:hover { background:var(--med-dark); }
.disclaimer { background:#FFF4E5; border-left:4px solid #E8890C; padding:.7rem .9rem; border-radius:8px; font-size:.85rem; color:#5a3a05; }
</style>
""", unsafe_allow_html=True)


# ============================ XỬ LÝ LỖI & GỌI AGENT ============================
class AgentError(Exception):
    """Lỗi đã được chuyển thành thông báo tiếng Việt thân thiện."""


def friendly_error(agent, e):
    msg = str(e)
    low = msg.lower()
    if isinstance(e, (gexc.InvalidArgument, gexc.PermissionDenied, gexc.Unauthenticated)) or \
            "api key" in low or "api_key" in low:
        return f"🔑 {agent}: API Key không hợp lệ hoặc không có quyền truy cập. Vui lòng kiểm tra lại khóa này."
    if isinstance(e, gexc.ResourceExhausted) or "429" in low or "quota" in low:
        return f"⏳ {agent}: Vượt giới hạn tần suất/hạn mức (Rate Limit 429). Vui lòng đợi 1–2 phút rồi thử lại, hoặc dùng API Key khác."
    if isinstance(e, gexc.NotFound):
        return f"🔎 {agent}: Không tìm thấy model đã chọn. Hãy chọn model khác ở thanh bên."
    if isinstance(e, (gexc.ServiceUnavailable, gexc.DeadlineExceeded, gexc.RetryError,
                      gexc.InternalServerError, ConnectionError, TimeoutError)) or \
            "connect" in low or "timeout" in low or "unavailable" in low:
        return f"🌐 {agent}: Lỗi kết nối mạng hoặc máy chủ Google tạm thời không phản hồi. Kiểm tra Internet và thử lại."
    return f"❌ {agent}: Đã xảy ra lỗi không mong muốn: {msg[:300]}"


def call_agent(agent_name, api_key, model_name, system_prompt, user_prompt,
               json_mode=False, temperature=0.2):
    try:
        genai.configure(api_key=api_key)  # cấu hình lại ngay trước mỗi lần gọi để dùng đúng key của từng Agent
        cfg = {"temperature": temperature, "max_output_tokens": 8192}
        if json_mode:
            cfg["response_mime_type"] = "application/json"
        model = genai.GenerativeModel(model_name=model_name, system_instruction=system_prompt,
                                      generation_config=cfg)
        resp = model.generate_content(user_prompt)
        try:
            text = resp.text
        except ValueError:
            raise AgentError(f"🚫 {agent_name}: Phản hồi bị chặn bởi bộ lọc an toàn hoặc rỗng. Hãy diễn đạt lại dữ liệu đầu vào.")
        if not text or not text.strip():
            raise AgentError(f"⚠️ {agent_name}: Mô hình trả về nội dung rỗng. Vui lòng thử lại.")
        return text.strip()
    except AgentError:
        raise
    except Exception as e:  # noqa: BLE001
        raise AgentError(friendly_error(agent_name, e)) from e


def pretty_json(text):
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        return json.dumps(json.loads(cleaned), ensure_ascii=False, indent=2), True
    except json.JSONDecodeError:
        return cleaned, False


MAX_CHARS_PER_SOURCE = 120000
MAX_CHARS_TOTAL = 300000


def extract_text(uploaded):
    """Đọc nội dung từ file PDF / DOCX / TXT / MD. Trả về (text, cảnh_báo)."""
    name = uploaded.name.lower()
    data = uploaded.getvalue()
    try:
        if name.endswith(".pdf"):
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            parts = [f"[Trang {i}]\n" + (pg.extract_text() or "") for i, pg in enumerate(reader.pages, 1)]
            text = "\n".join(parts)
            if len(re.sub(r"\[Trang \d+\]|\s", "", text)) < 50:
                return "", "không đọc được chữ (có thể là PDF dạng ảnh/scan)"
        elif name.endswith(".docx"):
            from docx import Document
            doc = Document(io.BytesIO(data))
            lines = [p.text for p in doc.paragraphs]
            for t in doc.tables:
                for row in t.rows:
                    lines.append(" | ".join(c.text.strip() for c in row.cells))
            text = "\n".join(lines)
        else:
            text = data.decode("utf-8", errors="ignore")
    except Exception as e:  # noqa: BLE001
        return "", f"lỗi khi đọc file ({str(e)[:100]})"
    note = None
    if len(text) > MAX_CHARS_PER_SOURCE:
        text = text[:MAX_CHARS_PER_SOURCE]
        note = f"quá dài, chỉ dùng {MAX_CHARS_PER_SOURCE:,} ký tự đầu"
    return text.strip(), note


# ============================ SIDEBAR ============================
with st.sidebar:
    st.header("⚙️ Cấu hình")
    key1 = st.text_input("API Key 1 (Manager)", type="password", help="Lấy tại aistudio.google.com/apikey")
    key2 = st.text_input("API Key 2 (Employee)", type="password")
    key3 = st.text_input("API Key 3 (Tester)", type="password")
    model_name = st.selectbox("Model", ["gemini-2.5-flash", "gemini-2.0-flash"])
    mode = st.radio("Chế độ hiển thị", [
        "Chế độ Thực hành (Chỉ hiện kết quả cuối)",
        "Chế độ Giảng dạy/Debug (Hiển thị từng bước xử lý của cả 3 Agent)"])
    debug = mode.startswith("Chế độ Giảng dạy")
    st.markdown("---")
    st.markdown(
        '<div class="disclaimer"><b>⚠️ Miễn trừ trách nhiệm y khoa</b><br>'
        'GEM AI là công cụ hỗ trợ học tập và tham khảo, <b>không thay thế</b> phán đoán lâm sàng của '
        'dược sĩ, bác sĩ. Kết quả do AI tạo ra có thể sai sót; mọi liều dùng và quyết định điều trị '
        'phải được xác minh với tài liệu chính thống. Không nhập thông tin định danh thật của bệnh nhân.</div>',
        unsafe_allow_html=True)

# ============================ MÀN HÌNH CHÍNH ============================
st.markdown('<div class="hero"><h1>💊 GEM AI - Trợ lý Thực hành Dược lâm sàng</h1>'
            '<p>Hệ thống 3 AI Agent phối hợp: Manager bóc tách → Employee phân tích dược lý → '
            'Tester thẩm định chéo & hoàn thiện báo cáo.</p></div>', unsafe_allow_html=True)

if "case_input" not in st.session_state:
    st.session_state.case_input = ""
if "result" not in st.session_state:
    st.session_state.result = None


def load_sample(name):
    st.session_state.case_input = SAMPLES[name]


st.markdown("**Nạp ca lâm sàng mẫu:**")
cols = st.columns(len(SAMPLES))
for col, name in zip(cols, SAMPLES):
    col.button(name, on_click=load_sample, args=(name,), use_container_width=True)

case_text = st.text_area("Thông tin ca lâm sàng / đơn thuốc / câu hỏi", key="case_input", height=300,
                         placeholder="Nhập tuổi, cân nặng, chẩn đoán, creatinin huyết thanh, danh sách thuốc và câu hỏi...")

# ---- Nguồn tài liệu tham chiếu cho Tester ----
sources, source_names = [], []
with st.expander("📚 Nguồn tài liệu tham chiếu cho Tester (tùy chọn)"):
    st.caption("Tester sẽ đối chiếu báo cáo với các nguồn này và trích dẫn [Nguồn n]. "
               "Nên dùng đoạn/chương liên quan (Dược thư, phác đồ, tờ HDSD, bảng hiệu chỉnh liều...) thay vì cả cuốn sách.")
    files = st.file_uploader("Tải tài liệu (PDF, DOCX, TXT, MD)", type=["pdf", "docx", "txt", "md"],
                             accept_multiple_files=True)
    pasted = st.text_area("Hoặc dán trực tiếp đoạn tài liệu/đáp án chuẩn", height=150, key="paste_src",
                          placeholder="Ví dụ: bảng hiệu chỉnh liều Vancomycin theo CrCl, trích đoạn phác đồ...")
    for f in files or []:
        txt, note = extract_text(f)
        if not txt:
            st.warning(f"⚠️ {f.name}: {note or 'file rỗng'} - đã bỏ qua.")
            continue
        sources.append(txt)
        source_names.append(f.name)
        st.success(f"✅ {f.name}: {len(txt):,} ký tự" + (f" ({note})" if note else ""))
    if pasted.strip():
        sources.append(pasted.strip()[:MAX_CHARS_PER_SOURCE])
        source_names.append("Văn bản dán trực tiếp")
        st.success(f"✅ Văn bản dán trực tiếp: {len(pasted.strip()):,} ký tự")

sources_text = ""
for i, (nm, tx) in enumerate(zip(source_names, sources), 1):
    if len(sources_text) + len(tx) > MAX_CHARS_TOTAL:
        st.warning(f"Tổng dung lượng nguồn vượt giới hạn, bỏ qua từ [Nguồn {i}] ({nm}) trở đi.")
        source_names = source_names[:i - 1]
        break
    sources_text += f"\n\n=== [Nguồn {i}: {nm}] ===\n{tx}"

if st.button("🔬 Phân tích Ca lâm sàng", type="primary", use_container_width=True):
    if not (key1.strip() and key2.strip() and key3.strip()):
        st.error("Vui lòng nhập đủ 3 API Key (Manager, Employee, Tester) ở thanh bên trái.")
    elif len(case_text.strip()) < 20:
        st.error("Vui lòng nhập thông tin ca lâm sàng (tối thiểu vài dòng) hoặc chọn một ca mẫu.")
    else:
        st.session_state.result = None
        try:
            with st.status("Đang khởi động hệ thống đa tác tử...", expanded=True) as status:
                st.write("🗂️ **Agent 1 – Manager** đang bóc tách và chuẩn hóa dữ liệu lâm sàng...")
                manager_raw = call_agent("Manager", key1.strip(), model_name, MANAGER_PROMPT,
                                         "DỮ LIỆU LÂM SÀNG THÔ:\n" + case_text, json_mode=True, temperature=0.0)
                manager_json, ok = pretty_json(manager_raw)
                if not ok:
                    st.warning("Manager trả JSON chưa chuẩn; hệ thống vẫn chuyển tiếp nội dung cho Employee.")

                st.write("💊 **Agent 2 – Employee** đang phân tích dược lý, hiệu chỉnh liều, tra cứu tương tác...")
                employee_draft = call_agent(
                    "Employee", key2.strip(), model_name, EMPLOYEE_PROMPT,
                    "DỮ LIỆU CHUẨN HÓA TỪ MANAGER (JSON):\n" + manager_json +
                    "\n\nDỮ LIỆU GỐC (để đối chiếu):\n" + case_text, temperature=0.2)

                st.write("🛡️ **Agent 3 – Tester** đang thẩm định chéo, phát hiện ảo giác và hoàn thiện báo cáo...")
                tester_system = TESTER_PROMPT + (SOURCE_RULES if sources_text else "")
                tester_input = ("DỮ LIỆU GỐC:\n" + case_text + "\n\nJSON CỦA MANAGER:\n" + manager_json +
                                "\n\nBẢN THẢO CỦA EMPLOYEE:\n" + employee_draft)
                if sources_text:
                    tester_input += "\n\nNGUỒN TÀI LIỆU DO NGƯỜI DÙNG CUNG CẤP:" + sources_text
                    st.write(f"📚 Tester sử dụng {len(source_names)} nguồn tài liệu làm cơ sở đối chiếu.")
                final_report = call_agent("Tester", key3.strip(), model_name, tester_system,
                                          tester_input, temperature=0.1)
                status.update(label="✅ Hoàn tất: cả 3 Agent đã xử lý xong", state="complete", expanded=False)

            st.session_state.result = {"manager": manager_json, "employee": employee_draft,
                                       "final": final_report, "sources": list(source_names), "time": datetime.now().strftime("%d/%m/%Y %H:%M")}
        except AgentError as e:
            st.error(str(e))

# ============================ KẾT QUẢ ============================
res = st.session_state.result
if res:
    st.markdown("---")
    st.subheader("📋 Kết quả")
    if res.get("sources"):
        st.caption("📚 Nguồn đã dùng để thẩm định: " + "; ".join(f"[Nguồn {i}] {n}" for i, n in enumerate(res["sources"], 1)))
    if debug:
        tab1, tab2, tab3 = st.tabs(["🗂️ Manager (JSON)", "💊 Employee (Bản thảo)", "🛡️ Tester (Báo cáo cuối)"])
        with tab1:
            st.code(res["manager"], language="json")
        with tab2:
            st.markdown(res["employee"])
        with tab3:
            st.markdown(res["final"])
    else:
        st.markdown(res["final"])

    stamp = f"\n\n---\n*Tạo bởi GEM AI lúc {res['time']}. Chỉ mang tính tham khảo.*"
    c1, c2 = st.columns(2)
    c1.download_button("⬇️ Tải báo cáo (.md)", res["final"] + stamp, file_name="gem_ai_bao_cao.md",
                       mime="text/markdown", use_container_width=True)
    c2.download_button("⬇️ Tải báo cáo (.txt)", res["final"] + stamp, file_name="gem_ai_bao_cao.txt",
                       mime="text/plain", use_container_width=True)
