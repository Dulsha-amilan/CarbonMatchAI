# CarbonMatchAI — ව්‍යාපෘති හැඳින්වීම සහ ඉදිරි සංවර්ධන සැලැස්ම

මෙම ලේඛනය `CarbonMatchAI_Technical_Specification_v3.docx` (වෙළුම 3.0 — 2026 දෙසැම්බර් 1) පිරිවිතරය ඇසුරින් සකස් කරන ලද සිංහල මාර්ගෝපදේශයයි.

---

## 1. මෙම ව්‍යාපෘතිය කුමක්ද? (CarbonMatchAI යනු කුමක්ද?)

**CarbonMatchAI** යනු ගොඩනැගිලි ඉදිකිරීම් ක්ෂේත්‍රයේ **BIM ආකෘති (IFC ගොනු)** කියවා, එහි ඇති එක් එක් ගොඩනැගිලි අංගය (element) සඳහා සුදුසුම **Environmental Product Declaration (EPD)** දත්ත ගැලපීම (matching) සහ EPD දත්ත නොමැති නිෂ්පාදන සඳහා කාබන් අගයන් **ඇස්තමේන්තු කිරීම (estimation)** සිදු කර, සම්පූර්ණ විගණන වාර්තාවක් (audit trail) සමඟ **මූලික කාබන් තක්සේරුවක් (Upfront Carbon Assessment — Modules A1–A5)** ලබාදෙන **Agentic AI පද්ධතියකි**.

### මෙය ගොඩනැගීමට ප්‍රධාන හේතු දෙකක් ඇත:
1. **නියාමන අවශ්‍යතා (Regulatory Demand):** ඕස්ට්‍රේලියාවේ (විශේෂයෙන් NSW Sustainable Buildings SEPP, BASIX, NABERS Embodied Carbon, Green Star සහ NCC 2025/2028) නව ගොඩනැගිලි සඳහා කාබන් විමෝචනය වාර්තා කිරීම අනිවාර්ය වී ඇති අතර, සුදුසුකම් ලත් වෘත්තිකයෙකු (assessor/QS) විසින් එම දත්ත සත්‍යාපනය කළ යුතුය.
2. **දත්තවල ඇති හිඩැස් (Data Gap):**
   - බොහෝ නිෂ්පාදන සඳහා තවමත් EPD දත්ත නොමැත (පරීක්ෂා කළ BIM වස්තූන්ගෙන් සෘජුවම ගැලපිය හැකි වූයේ 5.5% ක් පමණි).
   - IFC ගොනුවලින් 25%–33% ක් පමණ අංගවලට ද්‍රව්‍ය (material) නිවැරදිව සඳහන් නොවී පැමිණේ.
   - EPD එකක් භාවිතා කිරීමට පෙර එහි PCR, ඒකක (units), අදියර (modules) සහ වලංගු කාලය පරීක්ෂා කළ යුතුය.

### මෙහි ප්‍රධාන නව්‍යතාවය (Research Contribution)
සාමාන්‍ය කාබන් ගණනය කිරීමේ මෘදුකාංගවලින් මෙය වෙනස් වන්නේ:
- ද්‍රව්‍ය සඳහන් නොවූ අසම්පූර්ණ IFC දත්ත විශ්ලේෂණය කර ද්‍රව්‍යය අනුමාන කිරීම (**Material Interpretation**).
- EN 15804 නීති රීති යන්ත්‍රිකව පරීක්ෂා කර නුසුදුසු EPD ඉවත් කිරීම (**Admissibility Checking**).
- EPD නොමැති නිෂ්පාදන සඳහා සමාන නිෂ්පාදන (analogues) ඇසුරින් ජාතික පෙරනිමි අගයන්ට (national default factors) වඩා නිවැරදි කාබන් අගයක් සහ විශ්වාසනීය පරාසයක් ඇස්තමේන්තු කිරීම (**Factor Estimation**).
- සෑම ප්‍රතිඵලයකටම දත්ත ගුණාත්මක මට්ටමක් (**Data Quality Tier 1–4 / Unresolved**) සහ සම්පූර්ණ විගණන සටහනක් (**Audit Trail**) ලබා දීම.

> **සැලකිය යුතුයි:** මෙම ව්‍යාපෘතිය මෘදුකාංග නිෂ්පාදනයක් ලෙස මෙන්ම **Automation in Construction** (Q1) ජර්නලයට පර්යේෂණ පත්‍රිකාවක් ඉදිරිපත් කිරීමේ අරමුණින් ද සැලසුම් කර ඇත.

---

## 2. පද්ධතියේ සීමාවන් සහ ක්‍රියාකාරී මාදිලි (Scope & Modes)

### විෂය පථය (Scope Boundary)
| ඇතුළත් වන දේ (In Scope) | ඇතුළත් නොවන දේ (Out of Scope) |
| :--- | :--- |
| IFC ආකෘති ආනයනය සහ ප්‍රමාණ ලබාගැනීම | නිෂ්පාදකයින් වෙනුවෙන් අලුතින් EPD සෑදීම |
| Bill of Quantities (BOQ) ආනයනය (Concept mode) | ටෙන්ඩර් ලේඛන සැකසීම |
| Admissibility පරීක්ෂාව සහිත EPD ගැලපීම | මෙහෙයුම් බලශක්තිය (Modules B1–B7) |
| EPD නොමැති විට කාබන් අගයන් ඇස්තමේන්තු කිරීම | අනෙකුත් EN 15804 දර්ශක ඇස්තමේන්තු කිරීම |
| Modules A1–A3 (පළමුව) සහ A4–A5 | පිරිවැය ඇස්තමේන්තු (Cost estimation) |
| Global Warming Potential (GWP) පමණක් ගණනය | ව්‍යුහාත්මක හෝ තාප විශ්ලේෂණ |

### ක්‍රියාකාරී මාදිලි දෙක (Operating Modes)
1. **Concept Mode (මුලින් ගොඩනැගීමට නිර්දේශිතයි):** මූලික සැලසුම් අදියරේදී BOQ හෝ සරල ආකෘති ඇසුරින් ඉක්මන් විකල්ප සංසන්දනය සඳහා.
2. **Detailed Mode (දෙවනුව):** සවිස්තරාත්මක IFC ආකෘති ඇසුරින් නිෂ්පාදන-විශේෂිත EPD යොදාගෙන නියාමන වාර්තා (NABERS/Green Star) සඳහා සාක්ෂි සැපයීමට.

---

## 3. පද්ධති නිර්මාණය සහ වැදගත්ම නීතිය (Architecture & Rules)

### 3.1 Hub-and-Spoke Agent ව්‍යුහය
පද්ධතියේ නියෝජිතයන් (Agents) එකිනෙකා සමඟ සෘජුව කතා නොකරයි. සියලුම සන්නිවේදනය **Orchestrator** හරහා සිදු වේ:
1. **Orchestrator:** කාර්යයන් සැලසුම් කිරීම, මෙහෙයවීම සහ Audit Log පවත්වාගැනීම.
2. **Interpretation Agent:** ද්‍රව්‍ය සඳහන් නොවූ අංගවල ද්‍රව්‍යය අනුමාන කිරීම (Confidence අගයක් සමඟ).
3. **Matching Agent:** දත්ත සමුදායෙන් ගැලපෙන EPD සෙවීම සහ වලංගුභාවය පරීක්ෂා කිරීම.
4. **Inference Agent:** EPD නොමැති විට සමාන නිෂ්පාදන (analogues) සහ ගණනය කිරීමේ ක්‍රමවේදය යෝජනා කිරීම.
5. **Verification Agent:** ප්‍රතිඵල පරීක්ෂා කර සැකසහිත අංග මිනිස් සමාලෝචනයට (Human Review) යොමු කිරීම.

### 3.2 Determinism Boundary (අනිවාර්ය නීතිය)
**භාෂා ආකෘතිය (LLM) කිසිවිටෙකත් ගණනය කිරීම්වලට ඇතුළත් වන සංඛ්‍යාත්මක කාබන් අගයක් (numeric impact value) නිපදවිය නොහැක.**
- LLM මගින් ලබාදෙන්නේ `epd_id`, `analogue_ids`, `method`, සහ `rationale` වැනි තීරණ පමණි.
- සියලුම ඒකක පරිවර්තන, කාබන් ගණනය කිරීම් සහ විශ්වාසනීය පරාස ගණනය කිරීම් **Python Deterministic කේතයෙන්** පමණක් සිදු කෙරේ.
- LLM ප්‍රතිචාරයක `gwp`, `co2e`, `value` වැනි සංඛ්‍යාත්මක ක්ෂේත්‍රයක් තිබුණහොත් `validate_response` මගින් එය ප්‍රතික්ෂේප කරනු ලැබේ (Test Case TC17).

### 3.3 Data Quality Tiers (දත්ත ගුණාත්මක මට්ටම්)
- **Tier 1:** නිෂ්පාදන-විශේෂිත EPD (Product-specific EPD) — සියලුම පරීක්ෂණ සමත්.
- **Tier 2:** කර්මාන්ත-සාමාන්‍ය EPD (Industry-average EPD).
- **Tier 3:** පද්ධතිය මගින් ඇස්තමේන්තු කළ අගය (Confidence threshold එකට ඉහළින්).
- **Tier 4:** ජාතික පෙරනිමි අගය (NABERS national default factor).
- **Unresolved:** පදනමක් සොයාගත නොහැකි අංග (මිනිස් සමාලෝචනයට යොමු කෙරේ; මුළු එකතුවෙන් ඉවත් කෙරේ).

---

## 4. තාක්ෂණික මෙවලම් (Technology Stack)

- **භාෂාව:** Python 3.11+
- **IFC කියවීම:** `IfcOpenShell` (LGPL)
- **BOQ කියවීම:** `pandas`, `openpyxl`
- **ඒකක සහ දත්ත වලංගුකරණය:** `Pint`, `Pydantic`
- **Vector Search:** `sentence-transformers` + `FAISS` (පසුව `pgvector`)
- **AI / Agents:** `Anthropic Python SDK` (LangGraph හෝ CrewAI වැනි framework භාවිතා නොකර, සරල පේළි ~20ක custom tool-use loop එකක්). Models: Claude Haiku 5.5, Sonnet 5.5, Opus 5.5 (හෝ Ollama/vLLM හරහා local open-weight models).
- **දත්ත ගබඩාව:** SQLite (සංවර්ධන කටයුතු සඳහා) / PostgreSQL (Pilot සඳහා).
- **වාර්තා සහ අතුරුමුහුණත:** `Jinja2` + `WeasyPrint` + `python-docx`; CLI සඳහා `Typer` (පළමුව), Web API සඳහා `FastAPI` (පසුව).
- **පරීක්ෂණ (Testing):** `pytest`, `pytest-cov`, `ruff`.

---

## 5. ෆෝල්ඩර ව්‍යුහය (Repository Layout)

```text
carbonmatch/
  ifc/          intake.py  parse.py  quantities.py  materials.py  evidence.py
  epd/          sources.py  schema.py  index.py  loader.py
  rules/        pcr.py  units.py  modules.py  validity.py  tiers.py
  agents/       loop.py  interpret.py  match.py  infer.py  verify.py  schemas.py
  calc/         gwp.py  intervals.py
  audit/        log.py  models.py
  cache/        store.py
  orchestrate.py
  config.py
  cli.py
tests/
  unit/         # Deterministic කේත සඳහා ඒකක පරීක්ෂණ (No network)
  agents/       # Fixture මත පදනම් වූ නියෝජිත හැසිරීම් පරීක්ෂණ (k වාර ගණනක් run කර stability මැනීම)
  e2e/          # සම්පූර්ණ IFC ආකෘති පරීක්ෂණ
  fixtures/     # කුඩා IFC ගොනු, recorded tool responses, EPD නියැදි
data/           # Version control වලට ඇතුළත් නොකෙරේ
scripts/        fetch_epd_australasia.py  fetch_ec3.py  build_index.py
docs/           # තාක්ෂණික පිරිවිතර සහ versioned prompts (docs/prompts/)
```

**වැදගත් කේත නීති:**
- LLM ඇමතිය හැක්කේ `agents/` යටතේ ඇති කේතයට පමණි.
- `rules/` සහ `calc/` සම්පූර්ණයෙන්ම deterministic විය යුතු අතර ජාල ඇමතුම් (network calls) නොතිබිය යුතුය.

---

## 6. ඉදිරියට අපි කළ යුතු දේ — සංවර්ධන සැලැස්ම (Action Plan)

පිරිවිතරයේ **12.5, 13 සහ Appendix A** කොටස්වලට අනුව, අප ඉදිරියේදී කළ යුතු කාර්යයන් පහත පරිදි පෙළගැස්විය හැකිය.

### පියවර 0: වහාම ආරම්භ කළ යුතු ප්‍රමුඛ කටයුතු (Critical Path)
1. **දත්ත සහ බලපත්‍ර ඉල්ලීම් (Week 1 සිටම):**
   - **EPD Australasia**, **EC3 (Building Transparency)**, සහ **NABERS national factors** දත්ත පර්යේෂණ/භාවිතය සඳහා බලපත්‍ර අවසරය ලබාගැනීම.
   - විවිධ ගුණාත්මක මට්ටම්වල **IFC ආකෘති අවම වශයෙන් 6ක්** (එකම ගොඩනැගිල්ල authoring tools 2කින් export කළ ආකෘති 2ක් ඇතුළුව) සපයා ගැනීම.
2. **Novelty තහවුරු කිරීම:** Research Question 1 සඳහා ඕස්ට්‍රේලියාවේ සමාන අධ්‍යයනයක් මෑතකදී පළ වී ඇත්දැයි ඉලක්කගත සාහිත්‍ය සෙවීමක් (targeted search) සිදු කිරීම.
3. **දත්ත රහස්‍යතාව (Confidentiality):** හවුල්කරුවන්ගේ IFC ගොනු cloud API වෙත යැවිය හැකිදැයි තහවුරු කර ගැනීම (සෑම විටම geometry සහ client identifiers ඉවත් කර descriptors පමණක් යැවිය යුතුය).

---

### සංවර්ධන අදියර 6 (Development Phases — සති 8ක සැලැස්ම)

#### අදියර 1 සහ 2: සාහිත්‍ය විමර්ශනය සහ දත්ත එකතු කිරීම
- Systematic literature review සම්පූර්ණ කර පර්යේෂණ ප්‍රශ්න (RQ1–RQ4) ස්ථිර කිරීම.
- EPD corpus, IFC benchmark models, NABERS factors සහ assessor reference material labels එකතු කිරීම.

#### අදියර 3 (සතිය 1): Deterministic Scaffold සහ BIM Import ගොඩනැගීම
**කිසිදු AI නියෝජිතයෙකු (Agent) ලිවීමට පෙර BIM Import පද්ධතිය සම්පූර්ණයෙන් ගොඩනැගිය යුතුය.**
Appendix A අනුව පළමු දින 10යේ ක්‍රියාකාරී සැලැස්ම:
- **දින 1:** Python 3.11+ virtual environment සැකසීම (`ifcopenshell`, `pydantic`, `pint`, `anthropic`, `sentence-transformers`, `faiss-cpu`, `pytest`, `ruff`) සහ repo පිහිටුවීම.
- **දින 2:** විවිධ IFC ගොනු 3ක් විවෘත කර schema (`IFC2X3`, `IFC4`, `IFC4X3`), element ගණන සහ material association ප්‍රතිශතය පරීක්ෂා කිරීම.
- **දින 3–4:** **Intake සහ Validation Ladder (`ifc/intake.py`):** ගොනු වර්ගය (`.ifc`, `.ifczip`, `.ifcxml`), ප්‍රමාණය, ISO-10303-21 header, schema පරීක්ෂාව, `IfcProject`/`IfcUnitAssignment` සහ spatial structure පරීක්ෂා කිරීම (පරීක්ෂණ 1–5 අසමත් වුවහොත් reject; 6–7 warn).
- **දින 5–6:** **Quantity Extraction (`ifc/quantities.py`):** Base quantity sets -> Other quantity sets -> `ifcopenshell.geom` පිළිවෙලට ප්‍රමාණ ලබාගැනීම, Net අගයන්ට ප්‍රමුඛතාව දීම සහ සියලුම ඒකක SI ඒකකවලට පරිවර්තනය කිරීම.
- **දින 7–8:** **Material Resolution සහ Layer Apportionment (`ifc/materials.py`):** `IfcMaterialLayerSet` වැනි බහු-ස්ථර අංගවල පරිමාව ඒවායේ ඝනකම (thickness) අනුපාතයට බෙදා `MaterialPortion` ලෙස වෙන් කිරීම.
- **දින 9:** **Evidence Bundle (`ifc/evidence.py`):** ද්‍රව්‍ය නොමැති අංග සඳහා class, `PredefinedType`, නම, `Type name`, classification codes (Uniclass/NATSPEC), property sets සහ මානයන් එකතු කිරීම (නියැදි 20ක් මිනිස් ඇසින් පරීක්ෂා කිරීම).
- **දින 10:** `ElementRecord` ගබඩා කිරීම, Failure Modes වාර්තාව සෑදීම, සහ `rules/` + `calc/` + `audit/` හරහා **End-to-End Thin Slice** එකක් (declared factors පමණක් යොදාගෙන) ධාවනය කිරීම.

#### අදියර 4 (සති 2–3): AI Agents සහ පරීක්ෂණ ගොඩනැගීම
- `agents/loop.py` (සහ `validate_response` no-numeric නීතිය) ගොඩනැගීම.
- **Interpretation, Matching, Inference, Verification** නියෝජිතයන් 4 දෙනා සහ ඔවුන්ගේ Pydantic schemas සෑදීම.
- Element signature + prompt version + model ID මත පදනම් වූ **Caching & Deduplication** (`cache/store.py`) ක්‍රියාත්මක කිරීම (උදා: එකම දොරවල් 50ක් සඳහා එක් AI ඇමතුමක් පමණක් යැවීම).
- **Test Cases TC01 සිට TC18 දක්වා** (විශේෂයෙන් `TC04–TC07` Admissibility, `TC13` Determinism, `TC14` Cache, `TC17` No-numeric rule, `TC18` Budget exhaustion) සඳහා unit, agent behaviour, සහ e2e පරීක්ෂණ ලිවීම.

#### අදියර 5 (සති 4–5): ඇගයීම (Evaluation) සහ ප්‍රතිඵල මැනීම
- **RQ1 (Estimation Accuracy):** සත්‍ය EPD ඇති නිෂ්පාදන සමූහයක EPD සඟවා (held-out set), පද්ධතියේ ඇස්තමේන්තු (MAPE) ජාතික පෙරනිමි අගය (NABERS baseline) සමඟ සංසන්දනය කිරීම.
- **RQ2 (Material Interpretation):** සුදුසුකම් ලත් assessor කෙනෙකුගේ දත්ත සමඟ සංසන්දනය කර නිරවද්‍යතාව මැනීම.
- **RQ3 (Admissibility):** නුසුදුසු යුගල (deliberately inadmissible pairs) නිවැරදිව ප්‍රතික්ෂේප වේදැයි මැනීම.
- **RQ4 (Confidence Calibration):** පද්ධතිය දෙන confidence අගය සහ සැබෑ දෝෂය අතර සහසම්බන්ධය මැනීම සහ threshold calibrate කිරීම.
- අවම වශයෙන් **LLM ආකෘති 2ක්** මත ධාවනය කර Decision Stability සහ Token Cost මැනීම.

#### අදියර 6 (සති 6–8+): Pilot ව්‍යාපෘතිය සහ පර්යේෂණ පත්‍රිකාව
- සැබෑ ව්‍යාපෘතියක Pilot පරීක්ෂාවක් සිදු කර assessor ප්‍රතිචාර ලබාගැනීම.
- Results, Discussion සහ Conclusion කොටස් ලියා *Automation in Construction* ජර්නලයට ඉදිරිපත් කිරීම.

---

## 7. සංවර්ධනයේදී අනුගමනය කළ යුතු නීති (Definition of Done)

ඕනෑම නව කේත කොටසක් අවසන් කළා සේ සැලකීමට පහත කරුණු සම්පූර්ණ විය යුතුය:
1. **Tests:** Deterministic කේත සඳහා Unit tests සහ නව agent හැසිරීම් සඳහා fixture tests තිබිය යුතුය.
2. **Determinism:** LLM මගින් කිසිදු සංඛ්‍යාත්මක කාබන් අගයක් නිකුත් නොවන බව තහවුරු විය යුතුය.
3. **Audit:** සෑම නව තීරණයක්ම evidence reference එකක් සමඟ audit log හි සටහන් විය යුතුය.
4. **Cost:** සෑම නව model call එකකම token භාවිතය සහ පිරිවැය සටහන් විය යුතුය.
5. **Config:** කිසිදු threshold අගයක් කේතය තුළ hard-code නොකළ යුතුය (`config.py` භාවිතා කරන්න).
6. **Docs:** හැසිරීමේ වෙනසක් කළහොත් මෙම පිරිවිතර ලේඛනයද යාවත්කාලීන කළ යුතුය.
