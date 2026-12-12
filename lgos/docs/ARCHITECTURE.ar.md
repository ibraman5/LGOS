# LGOS – التصور المعماري

نظام تشغيل الحكومة المحلية (Local Government Operating System). هذه الوثيقة هي المرجع المعماري للمشروع، وتوضح ما نُفِّذ في المرحلة الأولى وما بقي للمراحل التالية.

## 1. المبادئ الحاكمة

| المبدأ | كيف يُطبَّق في الكود |
|---|---|
| **مستقل عن نموذج الحكم** (Government-Agnostic) | لا توجد في الكود مسميات مثبتة مثل "وزارة" أو "أمانة". أنواع الوحدات والأدوار والوحدات المفعلة والاختصاصات كلها بيانات يضبطها المسؤول المخول (جدولا `org_unit_types` و`government_profile`). |
| **الاختصاص قبل الحجم** | المزايا تُفعَّل بحسب اختصاصات الحكومة المسجلة في الملف المؤسسي وسجل الوحدات، لا بحسب عدد الموظفين. |
| **لا تغيير شكلي** | كل تغيير هيكلي يمر عبر محرك إعادة الهيكلة، الذي ينقل الميزانيات والموظفين والصلاحيات والمعاملات في معاملة قاعدة بيانات واحدة، مع فحوص سلامة قبل التنفيذ وبعده. |
| **الإنسان يقرر** | المستشار الذكي والمحاكي والنماذج التحليلية تقترح وتعد مسودات فقط. الاعتماد والتنفيذ بيد صاحب الصلاحية، مع فصل المهام. |
| **الاستقلال المؤسسي مضمون تقنياً** | الوحدات المصنفة "قضائية" أو "رقابية" لا تغطيها الصلاحيات العامة للسلطة التنفيذية، ولا يمكن للمحرك نقلها تحت تبعية تنفيذية. |
| **قابلية التتبع** | كل رقم في المحاكي ولوحة القيادة وإجابات المستشار يحمل مصدره (الجدول والسجلات). كل إجراء حساس يُسجَّل في سجل تدقيق متسلسل بالبصمات (hash chain). |

## 2. المعمارية العامة

**Modular Monolith**: تطبيق خلفي واحد، مقسم داخلياً إلى وحدات لكل منها نماذجها وخدماتها وواجهاتها البرمجية. التواصل بين الوحدات يمر عبر طبقة الخدمات لا عبر الجداول مباشرة، مما يسهّل فصل أي وحدة لاحقاً إلى خدمة مستقلة.

```
┌──────────────── Nginx (TLS، رؤوس أمان، ملفات الواجهة) ───────────────┐
│                                                                       │
│  React + TypeScript (عربي/إنجليزي، RTL/LTR، فاتح/داكن، Leaflet)       │
│                          │  HTTPS + جلسة httpOnly + رمز CSRF          │
│  ┌───────────────────────▼───────────────────────────────────────┐   │
│  │ FastAPI – Modular Monolith                                      │   │
│  │  core: الهوية والجلسات، RBAC/ABAC، سجل الوحدات، التدقيق، الإعدادات │   │
│  │  org · hr · finance · services · projects · companies · ops    │   │
│  │  restructuring · simulator · memory · dashboard                 │   │
│  │  advisor ──► مزود النموذج اللغوي (OpenAI-compatible/Anthropic/  │   │
│  │              Ollama محلي) – الإعدادات في .env فقط              │   │
│  └───────────────────────┬───────────────────────────────────────┘   │
│        PostgreSQL 16 + PostGIS            Redis (اختياري: حد الطلبات) │
└───────────────────────────────────────────────────────────────────────┘
```

**سبب الاختيارات:** FastAPI وSQLAlchemy 2 وPydantic وAlembic كما طُلب، وهي مستقرة ومناسبة لفريق حكومي. PostgreSQL مع PostGIS للاستعلامات الجغرافية والبحث النصي وقيود السلامة والمشغّلات (triggers) التي تحمي سجل التدقيق. الجلسات من جهة الخادم بدل JWT في المتصفح، لأنها قابلة للإلغاء فوراً، وهذا مهم لنظام حكومي. الواجهة React + Vite + TypeScript بنظام تصميم خاص خفيف بدل مكتبة ثقيلة، لضمان دعم RTL الكامل.

## 3. الوحدات وعلاقاتها

| الوحدة | المحتوى | تعتمد على | حالة المرحلة الأولى |
|---|---|---|---|
| `core` | الملف المؤسسي للحكومة، المستخدمون، الجلسات، MFA، الأدوار، الصلاحيات، التفويض، سجل الوحدات، التدقيق | – | منفذة |
| `org` | الوحدات المؤسسية وأنواعها، التبعيات الثلاث (إدارية/مالية/رقابية)، السجل التاريخي | core | منفذة |
| `hr` | المناصب والموظفون وسجل التنقلات الوظيفية | org | أساسية (ما تحتاجه الهيكلة والمحاكي) |
| `finance` | السنوات المالية، بنود الميزانية بنسبها التاريخية، المصروفات | org | أساسية |
| `services` | أنواع الخدمات والطلبات والشكاوى ومؤشرات الالتزام بالمدة | org | أساسية (بدون محرك سير العمل الكامل) |
| `projects` | المشاريع وميزانياتها وجداولها ونسب إنجازها وانحرافاتها | org, finance | أساسية |
| `companies` | الشركات المحلية، الملكية، الأصل المؤسسي، البيانات المالية | org, finance | أساسية |
| `ops` | الأحياء (مضلعات PostGIS)، المرافق، المخالفات، الأزمات، الطبقات، البث المباشر | org | **منفذة (ميزة 4)** |
| `restructuring` | خطط إعادة الهيكلة، المعاينة، الاعتماد، التنفيذ الذري | org, hr, finance | **منفذة (ميزة 1)** |
| `simulator` | سيناريوهات القرارات وآثارها | org, hr, finance, services, projects | **منفذة (ميزة 2)** |
| `memory` | القرارات ونتائجها، التوجيهات، الدروس، الخط الزمني، ملف التسليم | org | **منفذة (ميزة 3)** |
| `dashboard` | مركز القيادة التنفيذي ولوحات مخصصة حسب الدور | الكل (اختيارياً) | منفذة |
| `advisor` | المستشار الذكي بأدوات قراءة محددة الصلاحيات | الكل (اختيارياً) | منفذة |
| `police`, `judiciary`, `citizen_portal`, `workflow`, `reports` | | | المراحل التالية |

## 4. تصميم قاعدة البيانات (المرحلة الأولى)

```
government_profile(id, name_ar, name_en, gov_type, level, jurisdictions[], fiscal_year_start, currency, settings)
org_unit_types(key, name_ar, name_en, rank, kind: administrative|authority|council|company|independent)
org_units(id, code, name_ar, name_en, type_key→org_unit_types,
          admin_parent_id→org_units, financial_parent_id→org_units, oversight_parent_id→org_units,
          independence: none|oversight|judicial, status: active|disabled|archived,
          mandate, successor_unit_id→org_units, established_on, dissolved_on)
org_unit_history(id, unit_id, change_type, before, after, plan_id, actor_id, justification, at)

users(id, username, full_name, email, password_hash(argon2), mfa_secret, mfa_enabled, is_active,
      failed_logins, locked_until, locale, home_unit_id)
sessions(id, token_hash, user_id, csrf_hash, created_at, last_seen_at, expires_at, ip, user_agent, mfa_passed)
permissions(key, module_key, description, is_sensitive)
roles(id, key, name_ar, name_en, is_system, require_mfa)  ── role_permissions(role_id, permission_key)
role_assignments(id, user_id, role_id, scope_unit_id?, include_descendants, scope_district_id?,
                 valid_from, valid_until, delegated_from_id?, granted_by, revoked_at, reason)

module_state(key, enabled, changed_by, changed_at)        ← المواصفات (التبعيات) في الكود
audit_events(id, at, actor_id, action, entity_type, entity_id, summary, data, justification,
             approved_by, ip, prev_hash, hash)            ← مشغّل يمنع UPDATE/DELETE

positions(id, unit_id, title_ar, title_en, grade, is_management, reports_to_id, status)
employees(id, employee_no, full_name, position_id, unit_id, monthly_salary*, hire_date, status)
employment_history(id, employee_id, from_unit_id, to_unit_id, from_position_id, to_position_id, reason, plan_id, at)

fiscal_years(year, status)
budget_lines(id, year, unit_id, category, allocated, committed, spent, status: active|closed,
             source_line_id→budget_lines, closed_reason, company_id?)
service_types(id, key, name_ar, name_en, owning_unit_id, sla_days, fee)
service_requests(id, ref, type_id, kind: request|complaint|report, status, priority, unit_id,
                 district_id, geom(Point,4326), created_at, due_at, closed_at, satisfaction)
projects(id, code, name_ar, name_en, unit_id, district_id, geom, planned_cost, actual_cost,
         planned_start, planned_end, forecast_end, progress, planned_progress, status, strategic, priority_score)
companies(id, name_ar, name_en, legal_form, activity, ownership_pct, capital, parent_company_id,
          origin_unit_id, status, board)  ── company_financials(company_id, year, revenue, expenses, ...)

districts(id, code, name_ar, name_en, population, geom(MultiPolygon,4326))
facilities(id, kind, name_ar, name_en, district_id, unit_id, geom)
violations(id, kind, status, district_id, unit_id, geom, detected_at, source)
incidents(id, ref, title, category, severity, status, lead_unit_id, district_id, geom, started_at, resolved_at)
incident_updates(id, incident_id, at, author_id, note, status)

restructuring_plans(id, ref, title, justification, status, created_by, submitted_at, approved_by,
                    approved_at, executed_by, executed_at, effective_year, preview, result)
restructuring_operations(id, plan_id, seq, op_type, params)

scenarios(id, kind, title, inputs, assumptions, results, created_by, created_at, plan_id?)

decisions(id, ref, title, context, options, decision_text, rationale, kind, status, proposed_by,
          approved_by, decided_at, review_date, expected_outcomes, tags, superseded_by_id, search)
decision_links(decision_id, entity_type, entity_id)
decision_outcomes(id, decision_id, metric, expected, actual, assessment, notes, recorded_by, at)
directives(id, ref, text, issued_by, issued_at, unit_id, due_date, status, progress_notes)
lessons(id, title, body, entity_type, entity_id, tags, author_id, at)
handover_briefs(id, unit_id, outgoing_user_id, incoming_user_id, generated_at, content)

advisor_conversations / advisor_messages / advisor_tool_calls(…, tool, args, permission, sources, redacted)
dashboard_prefs(user_id, layout)
```

**قواعد سلامة البيانات:** لا يُحذف سجل مالي أو وظيفي أو مؤسسي أبداً. الإلغاء أرشفة، والنقل ينشئ سجلاً جديداً يشير إلى الأصل (`source_line_id`، `employment_history`، `successor_unit_id`). بهذا يبقى السؤال "من أين جاءت هذه الميزانية؟" قابلاً للإجابة بعد أي عدد من عمليات الدمج والفصل.

## 5. الصلاحيات (RBAC + ABAC)

- **الصلاحية** مفتاح نصي مثل `org.restructure.approve`. يعرّفها كل module، ويجمعها **الدور**. الأدوار ليست ثابتة: يمكن إنشاء دور جديد وتحديد صلاحياته.
- **إسناد الدور** يحمل السمات (ABAC):
  - النطاق المؤسسي: وحدة محددة مع فروعها أو بدونها، أو النطاق العام.
  - النطاق الجغرافي: حي أو منطقة.
  - مدة الصلاحية: لدعم الصلاحيات المؤقتة.
  - مصدر التفويض: إن كان الإسناد تفويضاً من شخص آخر.
- **قرار الوصول:** تُمنح الصلاحية إذا وُجد إسناد سارٍ يحمل الصلاحية، ويغطي نطاقُه الوحدة المؤسسية والمنطقة الخاصتين بالمورد.
- **الوحدات المستقلة:** النطاق العام لا يغطي الوحدات ذات الاستقلال القضائي أو الرقابي. الوصول إليها يتطلب إسناداً صريحاً عليها نفسها، وهذا ضمان تقني لاستقلال القضاء والرقابة.
- **فصل المهام:**
  - معتمد خطة الهيكلة غير مُعِدّها.
  - معتمد القرار غير مقترحه.
  - المفوَّض لا يعيد التفويض.
  - التفويض لا يتجاوز نطاق ومدة الصلاحية الأصلية.
- **المصادقة متعددة العوامل (TOTP):** إلزامية للأدوار المعلَّمة بها، مثل الحاكم ومسؤول النظام.

## 6. تخصيص الحكومة المحلية

يضبط المسؤول المخول ما يلي دون أي تعديل في الكود:

- **الملف المؤسسي:** الاسم، النوع، مستوى الحكم، الاختصاصات، بداية السنة المالية، العملة.
- **أنواع الوحدات:** مثل وزارة، وكالة، إدارة عامة، قسم، هيئة، مجلس، شركة.
- **الأدوار وصلاحياتها.**
- **الوحدات المفعلة** في سجل الوحدات.
- **الهيكل نفسه.**

**سجل الوحدات:** يرفض تعطيل وحدة تعتمد عليها وحدة أخرى مفعلة، ويعرض العوائق المفتوحة، مثل أزمات قائمة. التعطيل لا يحذف أي بيانات.

## 7. الميزات الأربع المحورية

### 7.1 محرك إعادة الهيكلة

`مسودة ← مقدَّمة ← معتمدة ← منفذة` (أو `مرفوضة`).

**العمليات المتاحة:**
- إنشاء وحدة.
- نقل وحدة: تبعية إدارية أو مالية أو رقابية، كلٌّ على حدة.
- فك الارتباط وإلحاق الوحدة بالحاكم.
- الدمج.
- التقسيم بنسب.
- التحويل إلى هيئة مستقلة.
- التحويل إلى شركة.
- الأرشفة.
- إعادة التسمية.

**معاينة الأثر:** تُحسب العمليات على نسخة افتراضية من الهيكل، وتعرض ما سيتغير:
- بنود الميزانية التي ستنتقل.
- الموظفون الذين سيُعاد إسنادهم، والمناصب القيادية المتكررة.
- إسنادات الصلاحيات التي سيتغير نطاقها.
- الطلبات والمشاريع المفتوحة التي ستتحول مسؤوليتها.
- أي تحذيرات أو أخطاء.

**التنفيذ:** معاملة واحدة بقفل استشاري (advisory lock)، وفيها:
1. لقطة قبل التنفيذ.
2. تطبيق العمليات بالترتيب.
3. فحوص سلامة:
   - مجموع الاعتمادات النشطة لكل سنة لم يتغير.
   - لا دورات في الهيكل.
   - لا موظف في وحدة مؤرشفة.
   - لا صلاحية على وحدة مؤرشفة.
   - لا وحدة مستقلة تحت تبعية تنفيذية.
4. أي فشل يتراجع عن المعاملة كاملة.

بعد النجاح يُكتب سجل تاريخي لكل وحدة، ويُسجَّل حدث تدقيق يحمل المبررات واسم المعتمد.

### 7.2 محاكي القرارات

محرك حتمي (deterministic) لا يعتمد على النموذج اللغوي.

**السيناريوهات:**
- دمج وحدتين أو أكثر.
- تحويل خدمة إلى شركة أو إسنادها للقطاع الخاص.
- تخفيض ميزانية وحدة أو فئة بنسبة.
- إنشاء وحدة جديدة.

**كل نتيجة تتضمن:**
- **مالياً:** سنوياً، ولثلاث سنوات، وتكلفة انتقال لمرة واحدة.
- **إدارياً:** المناصب والوحدات ونطاق الإشراف.
- **تشغيلياً:** الطلبات، والالتزام بالمدة، والمشاريع المتأثرة.
- **المخاطر.**
- **ثلاثة مستويات:** متحفظ، وأساسي، ومتفائل.
- **قائمة الافتراضات:** قابلة للتعديل، مع قيمها.
- **مصادر كل رقم:** الجدول والسجلات.

**التحويل إلى خطة:** سيناريو الدمج أو التحويل إلى شركة يمكن تحويله إلى مسودة خطة هيكلة بضغطة، ثم يمر بمسار الاعتماد العادي.

### 7.3 الذاكرة المؤسسية

**سجل القرارات:** يحفظ لكل قرار سياقه، والبدائل التي دُرست، والمبررات، والنتائج المتوقعة بمقاييسها ومواعيد مراجعتها، ثم النتائج الفعلية المسجلة لاحقاً. يُربط القرار بالوحدات والمشاريع والسياسات.

**التوجيهات:** توجيهات الحاكم ومتابعة تنفيذها، مع التأخر المحسوب تلقائياً.

**الدروس المستفادة.**

**الخط الزمني لكل جهة:** يجمع القرارات والتغييرات الهيكلية والتوجيهات وأحداث التدقيق.

**البحث النصي:** PostgreSQL full-text.

**ملف التسليم والاستلام:**
- يُولَّد عند تغيير مسؤول الوحدة، ويمكن توليده يدوياً.
- يجمع:
  - القرارات المفتوحة والمستحقة للمراجعة.
  - التوجيهات القائمة.
  - المشاريع المتعثرة.
  - تنفيذ الميزانية.
  - تاريخ الهيكلة.
  - الدروس.
- يُحفظ نسخة ثابتة.

### 7.4 مركز العمليات المحلي

خريطة واحدة بطبقات مستقلة، تُشغَّل وتُطفأ وتُصفّى:
- الحدود والأحياء.
- البلاغات والطلبات والشكاوى.
- المشاريع.
- المخالفات.
- الأزمات.
- المرافق.

**الاستعلامات الجغرافية في PostGIS:** النقاط داخل المضلع، والتجميع حسب الحي، وصندوق الإحداثيات (bbox).

**البث المباشر:** آخر الأحداث عبر Server-Sent Events.

**المؤشرات حسب الحي.**

**إدارة الأزمات:**
- الإنشاء والتصعيد والإغلاق.
- سجل التحديثات.
- ربط البلاغات بالأزمة.

## 8. المستشار الذكي

- **لا تدريب ولا ضبط دقيق:** لا يُدرَّب أي نموذج ولا يُضبط (fine-tuning).
- **مزود قابل للتبديل:**
  - `openai_compatible`: يغطي OpenAI وvLLM وOllama وLM Studio وAzure بواجهة متوافقة.
  - `anthropic`.
  - `none`.
  - المفتاح في `.env` فقط ولا يصل للواجهة.
- **الأدوات:** كل أداة تعلن الصلاحية التي تتطلبها. لا يرى النموذج إلا الأدوات المسموحة للمستخدم الحالي، ونتائجها تُنقّى من الحقول الحساسة غير المسموحة.
- **أدوات القراءة:**
  - الهيكل.
  - الميزانية.
  - المؤشرات.
  - المشاريع.
  - الطلبات.
  - الشركات.
  - التقارير الجغرافية.
  - بحث الذاكرة المؤسسية (RAG بالبحث النصي، وقابل للتوسعة بـ pgvector).
  - تشغيل المحاكي.
- **أدوات المسودات:** إنشاء مسودة قرار، وإنشاء مسودة خطة هيكلة. تحتاج اعتماداً بشرياً، ولا توجد أداة تنفيذ.
- **السجلات:** تُحفظ المحادثات واستدعاءات الأدوات والمصادر التي استندت إليها كل إجابة.

## 9. الأمن

- **كلمات المرور:**
  - Argon2id.
  - حد أدنى للطول.
  - قفل الحساب بعد محاولات فاشلة.
- **الجلسات:**
  - رمز عشوائي في كعكة `httpOnly; Secure; SameSite=Strict`.
  - مخزن مُجزّأً (hash) في قاعدة البيانات.
  - مهلة خمول ومهلة مطلقة.
  - إلغاء فوري.
- **حماية CSRF:** رمز مزدوج، يُشترط على كل طلب معدِّل.
- **الحد من الطلبات:** على الدخول والمستشار، عبر Redis أو الذاكرة.
- **استعلامات قاعدة البيانات:** كلها عبر ORM أو معاملات مربوطة، ولا يُبنى SQL من النصوص.
- **الرؤوس الأمنية:** CSP وHSTS عبر Nginx، والواجهة تهرّب كل المحتوى.
- **سجل التدقيق غير قابل للتلاعب:**
  - كل حدث يحمل بصمة SHA-256 للحدث السابق.
  - مشغّل في قاعدة البيانات يمنع التعديل والحذف.
  - نقطة تحقق تكشف أي كسر في السلسلة.
- **الأسرار:** متغيرات البيئة فقط.

## 10. خطة التنفيذ

| المرحلة | المحتوى | الحالة |
|---|---|---|
| 1 | المعمارية، النواة، الصلاحيات، التدقيق، سجل الوحدات، الهيكل، **الميزات الأربع**، لوحة القيادة، المستشار، الواجهة، Docker، الاختبارات | **هذه الجولة** |
| 2 | محرك سير العمل القابل للتصميم + الخدمات البلدية الكاملة (تصاريح، تراخيص، تفتيش) + الإشعارات والتصعيد | لاحقاً |
| 3 | الموارد البشرية والمالية التفصيلية (رواتب، مشتريات، عقود، أصول) + الشركات (حوكمة، تضارب مصالح) | لاحقاً |
| 4 | بوابة المواطنين + الدفع + المواعيد | لاحقاً |
| 5 | وحدتا الشرطة والقضاء الاختياريتان (بفصل تقني كامل) + الرقابة والنزاهة | لاحقاً |
| 6 | محرك التقارير (PDF/Excel/CSV مجدولة) + النماذج التحليلية الإضافية + RAG بالمتجهات | لاحقاً |

## 11. الافتراضات الموثقة

1. **نشر واحد لكل حكومة محلية** (single-tenant):
   - عزل البيانات أقوى.
   - يتوافق مع متطلبات السيادة على البيانات.
   - تعدد الحكومات يتم بنشرات منفصلة.
2. **الإحداثيات:** WGS84 (EPSG:4326). البلاطات (tiles) قابلة للضبط، لأن الشبكات الحكومية الداخلية غالباً لا تصل إلى OpenStreetMap.
3. **البيانات التجريبية:**
   - حكومة وهمية باسم "محافظة الوادي الأخضر (بيانات تجريبية)".
   - تُحمَّل فقط بأمر صريح، ويُعلَّم الملف المؤسسي بأنه تجريبي (`is_demo`).
   - تُظهر الواجهة شريطاً دائماً يقول ذلك.
   - لا تُحمَّل في قاعدة بيانات تحتوي بيانات حقيقية؛ يرفض الأمر ذلك.
4. **المحاكي:** يقدّر ولا يتنبأ. كل افتراض ظاهر وقابل للتعديل، والنطاق (متحفظ/متفائل) يُعرض دائماً مع الرقم الأساسي.

## 12. إضافات الإصدار المتكامل 1.1

| الوحدة (المفتاح) | الجداول الرئيسية | ملاحظات التصميم |
|---|---|---|
| `workflow` | workflow_definitions, cases, case_events, case_attachments | تعريفات المسارات بيانات (JSON) بإصدارات. كل معاملة تجمّد نسخة من تعريفها. الشروط لغة آمنة `{field, op, value}` بلا eval. |
| `portal` | citizens, citizen_sessions, payments, appointment_slots, appointments | المواطنون في جدول وجلسات وكوكي مستقلة عن الموظفين. الهوية الوطنية تُحفظ HMAC فقط. الدفع عبر محوّل قابل للاستبدال. |
| `hr` (توسعة) | leave_requests, attendance, evaluations, vacancies, applicants, payroll_runs, payroll_lines | الرواتب تُرحَّل إلى بنود الميزانية. |
| `procurement` | vendors, purchase_requests, tenders, bids, contracts, contract_payments, commitments, assets | **المتاح = المعتمد − المحوّل − المصروف − الملتزم به.** الالتزامات تنتقل مع إعادة الهيكلة إلى البند الخلف. |
| `companies` (توسعة) | company_ownership_events, company_board_members | التنفيذ يكتب قراراً في الذاكرة المؤسسية. |
| `oversight` | audit_findings, finding_responses, integrity_reports, interest_declarations | الإفصاح يمنع الترسية والصرف تقنياً. |
| `police` | safety_reports, patrol_shifts | لا كيان للأشخاص. شبكة 250م. k-anonymity = 3. |
| `judiciary` | court_cases, hearings, judgments, judgment_corrections, regulations | مشغّل يمنع تعديل الأحكام وحذفها. الاستقلال عبر authz (domain = judicial). |
| `reports` | report_schedules, generated_reports | التقرير يعمل بصلاحيات مالكه وقت التشغيل. |
| `analytics` | ai_suggestions | كل اقتراح يُحفظ مع النموذج وقرار الإنسان لقياس الجودة. |
| البحث | semantic_chunks (pgvector، اختياري) | يُنشأ فقط إن توفر الامتداد، وإلا فبحث نصي. التصفية بالصلاحيات بعد الاسترجاع. |

**المجدول (`app/scheduler.py`):** عملية مستقلة بقفل استشاري (advisory lock). تنفذ التقارير المجدولة، وتصعيد المعاملات المتأخرة، وتحديث الفهرس.
