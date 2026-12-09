import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { AlertTriangle, Camera, Check, FileImage, Loader2, ShieldAlert, X } from "lucide-react";
import { extractVisionDocument } from "./api";
import type { VisionDocType, VisionExtractResult } from "./types";

const MAX_FILE_BYTES = 6 * 1024 * 1024;

const DOC_TYPE_META: Record<VisionDocType, { label: string; shortLabel: string; hint: string }> = {
  score_report: {
    label: "成绩单 / 排位截屏",
    shortLabel: "成绩单",
    hint: "支持高考成绩单、一分一段排位截屏（单张 <= 6 MB）",
  },
  physical_exam: {
    label: "体检表 / 限报核验",
    shortLabel: "体检表",
    hint: "支持高考体检结论表，辅助排查色盲/色弱/视力受限专业（<= 6 MB）",
  },
  charter_scan: {
    label: "招生章程截图",
    shortLabel: "章程截图",
    hint: "支持高校招生章程/专业目录/学费语种截图（<= 6 MB）",
  },
};

const KNOWN_FIELD_LABELS: Record<string, string> = {
  province: "省份",
  subject_group: "科类",
  score: "总分",
  rank: "省排位",
  foreign_language: "外语语种",
  institution_name: "目标高校",
  major_name: "重点专业",
  tuition_annual: "年学费（元/年）",
  charter_restriction_flags: "体检受限标识",
  excluded_majors: "建议排查/排斥专业",
  charter_restrictions: "章程限制条款",
  notes: "补充说明 / 结论",
};

const CANONICAL_KEYS_BY_TYPE: Record<VisionDocType, string[]> = {
  score_report: ["province", "subject_group", "score", "rank", "foreign_language", "notes"],
  physical_exam: ["charter_restriction_flags", "excluded_majors", "notes"],
  charter_scan: [
    "institution_name",
    "major_name",
    "tuition_annual",
    "foreign_language",
    "charter_restrictions",
    "notes",
  ],
};

const NUMERIC_KEYS = new Set(["score", "rank", "tuition_annual"]);
const ARRAY_KEYS = new Set(["charter_restriction_flags", "excluded_majors", "charter_restrictions"]);

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        resolve(reader.result);
      } else {
        reject(new Error(`无法读取文件 ${file.name}`));
      }
    };
    reader.onerror = () => reject(new Error(`读取文件 ${file.name} 失败`));
    reader.readAsDataURL(file);
  });
}

function splitListText(raw: string): string[] {
  return raw
    .split(/[,，、;；\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function formatFieldForInput(key: string, value: unknown): string {
  if (value == null) return "";
  if (Array.isArray(value)) return value.map((item) => String(item)).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  if (NUMERIC_KEYS.has(key) && typeof value === "number") return String(value);
  return String(value);
}

function normalizeEditedFields(
  original: Record<string, unknown>,
  draft: Record<string, unknown>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, rawVal] of Object.entries(draft)) {
    if (k === "subject_scores") {
      if (rawVal && typeof rawVal === "object" && !Array.isArray(rawVal)) {
        const cleanedScores: Record<string, number> = {};
        for (const [subj, scoreVal] of Object.entries(rawVal as Record<string, unknown>)) {
          const num = Number(scoreVal);
          if (subj.trim() && Number.isFinite(num) && String(scoreVal).trim() !== "") {
            cleanedScores[subj.trim()] = num;
          }
        }
        if (Object.keys(cleanedScores).length > 0) {
          out.subject_scores = cleanedScores;
        }
      }
      continue;
    }
    if (NUMERIC_KEYS.has(k)) {
      const str = String(rawVal ?? "").trim();
      if (!str) {
        if (k in original && original[k] === null) out[k] = null;
        continue;
      }
      const num = Number(str);
      out[k] = Number.isFinite(num) ? num : str;
      continue;
    }
    if (ARRAY_KEYS.has(k)) {
      const items = Array.isArray(rawVal)
        ? rawVal.map((x) => String(x).trim()).filter(Boolean)
        : splitListText(String(rawVal ?? ""));
      if (items.length > 0 || k in original) {
        out[k] = items;
      }
      continue;
    }
    if (typeof rawVal === "string") {
      const trimmed = rawVal.trim();
      if (trimmed || k in original) {
        out[k] = trimmed;
      }
      continue;
    }
    if (rawVal !== undefined) {
      out[k] = rawVal;
    }
  }
  return out;
}

interface VisionIntakeCardProps {
  allowedDocTypes: VisionDocType[];
  defaultDocType?: VisionDocType;
  contextHint?: string;
  compact?: boolean;
  title?: string;
  onApplyExtraction: (res: VisionExtractResult, editedFields: Record<string, unknown>) => void;
}

export function VisionIntakeCard({
  allowedDocTypes,
  defaultDocType,
  contextHint,
  compact = false,
  title,
  onApplyExtraction,
}: VisionIntakeCardProps) {
  const initialType =
    defaultDocType && allowedDocTypes.includes(defaultDocType)
      ? defaultDocType
      : allowedDocTypes[0] ?? "score_report";

  const [docType, setDocType] = useState<VisionDocType>(initialType);
  const [previews, setPreviews] = useState<string[]>([]);
  const [fileNames, setFileNames] = useState<string[]>([]);
  const [extracting, setExtracting] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<VisionExtractResult | null>(null);
  const [editedFields, setEditedFields] = useState<Record<string, unknown>>({});
  const [appliedNotice, setAppliedNotice] = useState<string | null>(null);

  const [newSubjName, setNewSubjName] = useState("");
  const [newSubjScore, setNewSubjScore] = useState("");

  const inputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!extracting) return;
    const timer = window.setInterval(() => {
      setElapsedSec((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [extracting]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const resetDraft = () => {
    abortRef.current?.abort();
    setPreviews([]);
    setFileNames([]);
    setResult(null);
    setEditedFields({});
    setErrorMsg(null);
    setNewSubjName("");
    setNewSubjScore("");
    if (inputRef.current) {
      inputRef.current.value = "";
    }
  };

  const handleFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const fileList = e.target.files;
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);

    setErrorMsg(null);
    setAppliedNotice(null);

    for (const file of files) {
      const looksLikeImage =
        file.type.startsWith("image/") || /\.(png|jpe?g|webp|bmp|gif)$/i.test(file.name);
      if (!looksLikeImage) {
        setErrorMsg(`文件「${file.name}」不是支持的图片格式，请上传 PNG/JPG/WEBP 图片。`);
        e.target.value = "";
        return;
      }
      if (file.size > MAX_FILE_BYTES) {
        const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
        setErrorMsg(`文件「${file.name}」大小 ${sizeMb} MB，超过 6 MB 限制，请压缩或裁剪后重试。`);
        e.target.value = "";
        return;
      }
    }

    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    setExtracting(true);
    setElapsedSec(0);
    setResult(null);

    try {
      const dataUrls = await Promise.all(files.map(readFileAsDataUrl));
      const imagesBase64: string[] = [];
      let detectedMime = files[0].type || "image/png";

      for (const url of dataUrls) {
        const match = /^data:([^;]+);base64,(.*)$/s.exec(url);
        if (match) {
          detectedMime = match[1] || detectedMime;
          imagesBase64.push(match[2]);
        } else {
          imagesBase64.push(url);
        }
      }

      setPreviews(dataUrls);
      setFileNames(files.map((f) => f.name));

      const res = await extractVisionDocument(
        {
          doc_type: docType,
          images_base64: imagesBase64,
          mime_type: detectedMime,
          context_hint: contextHint,
        },
        ctrl.signal,
      );

      setResult(res);
      setEditedFields({ ...res.extracted_fields });
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setErrorMsg(err instanceof Error ? err.message : "图片视觉识别失败");
      }
    } finally {
      setExtracting(false);
      e.target.value = "";
    }
  };

  const handleFieldChange = (key: string, value: string) => {
    setEditedFields((prev) => ({ ...prev, [key]: value }));
  };

  const subjectScoresObj: Record<string, unknown> =
    editedFields.subject_scores &&
    typeof editedFields.subject_scores === "object" &&
    !Array.isArray(editedFields.subject_scores)
      ? (editedFields.subject_scores as Record<string, unknown>)
      : {};

  const handleSubjectScoreChange = (subj: string, val: string) => {
    setEditedFields((prev) => ({
      ...prev,
      subject_scores: {
        ...subjectScoresObj,
        [subj]: val,
      },
    }));
  };

  const handleRemoveSubjectScore = (subj: string) => {
    const next = { ...subjectScoresObj };
    delete next[subj];
    setEditedFields((prev) => ({
      ...prev,
      subject_scores: next,
    }));
  };

  const handleAddSubjectScore = () => {
    const name = newSubjName.trim();
    const scoreStr = newSubjScore.trim();
    if (!name || !scoreStr) return;
    const num = Number(scoreStr);
    if (!Number.isFinite(num)) return;
    setEditedFields((prev) => ({
      ...prev,
      subject_scores: {
        ...subjectScoresObj,
        [name]: num,
      },
    }));
    setNewSubjName("");
    setNewSubjScore("");
  };

  const handleConfirmApply = () => {
    if (!result) return;
    const normalized = normalizeEditedFields(result.extracted_fields, editedFields);
    onApplyExtraction(result, normalized);
    setResult(null);
    setPreviews([]);
    setFileNames([]);
    setEditedFields({});
    setAppliedNotice("已按人工核对结果填入表单（未自动提交，请检查后自行触发执行）");
  };

  const meta = DOC_TYPE_META[docType] ?? DOC_TYPE_META.score_report;
  const activeDocType = result?.doc_type ?? docType;
  const canonicalKeys = CANONICAL_KEYS_BY_TYPE[activeDocType] ?? CANONICAL_KEYS_BY_TYPE.score_report;
  const extraKeys = result
    ? Object.keys(editedFields).filter(
        (k) => k !== "subject_scores" && !canonicalKeys.includes(k),
      )
    : [];
  const displayKeys = [...canonicalKeys, ...extraKeys];

  return (
    <div
      className={`rounded-xl border border-indigo-200 bg-indigo-50/40 ${
        compact ? "p-3 space-y-2.5" : "p-4 space-y-3"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-indigo-950">
          <Camera className="h-4 w-4 text-indigo-600" />
          <span>{title || "拍照 / 截图智能识图（Vision OCR · 人工复核门禁）"}</span>
        </div>

        {allowedDocTypes.length > 1 ? (
          <div className="flex flex-wrap items-center gap-1">
            {allowedDocTypes.map((dt) => (
              <button
                key={dt}
                type="button"
                disabled={extracting}
                onClick={() => {
                  setDocType(dt);
                  setAppliedNotice(null);
                }}
                className={`rounded-md border px-2 py-0.5 text-[11px] font-medium transition ${
                  docType === dt
                    ? "border-indigo-600 bg-indigo-600 text-white"
                    : "border-indigo-200 bg-white text-indigo-800 hover:bg-indigo-50"
                }`}
              >
                {DOC_TYPE_META[dt].shortLabel}
              </button>
            ))}
          </div>
        ) : (
          <span className="rounded bg-white border border-indigo-200 px-2 py-0.5 text-[10px] font-medium text-indigo-800">
            {meta.label}
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-dashed border-indigo-300 bg-white px-3 py-2 text-xs">
        <div className="text-[11px] text-slate-600">
          {fileNames.length > 0 ? (
            <span className="font-medium text-slate-800">已选：{fileNames.join("、")}</span>
          ) : (
            <span>{meta.hint}</span>
          )}
        </div>
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-indigo-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-indigo-700 transition">
          {extracting ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <FileImage className="h-3.5 w-3.5" />
          )}
          <span>{extracting ? `视觉解析中 ${elapsedSec}s…` : "选择图片上传识别"}</span>
          <input
            ref={inputRef}
            type="file"
            accept="image/*"
            multiple
            disabled={extracting}
            onChange={(e) => void handleFileChange(e)}
            className="hidden"
          />
        </label>
      </div>

      {extracting && (
        <div className="rounded-lg border border-indigo-200 bg-white px-3 py-2 text-[11px] text-indigo-800 flex items-center gap-2">
          <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
          <span>
            正在调用视觉模型提取结构化字段与原文引文（已耗时 {elapsedSec}s；若本地模型冷启动约需 60–90 秒）…
          </span>
        </div>
      )}

      {errorMsg && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800 flex items-start gap-2">
          <ShieldAlert className="h-4 w-4 shrink-0 text-rose-600 mt-0.5" />
          <span>{errorMsg}</span>
        </div>
      )}

      {appliedNotice && !result && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 flex items-center gap-1.5">
          <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
          <span>{appliedNotice}</span>
        </div>
      )}

      {result && (
        <div className="rounded-xl border border-amber-300 bg-white p-3.5 shadow-xs space-y-3 text-xs">
          {/* Mandatory Human-Review Warning Banner */}
          <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-900 flex items-start gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600 mt-0.5" />
            <span>
              AI 视觉识别草稿：请人工核对字段与原文引文，确认无误后再点击应用，绝不自动提交或覆盖档案
            </span>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`rounded border px-1.5 py-0.5 font-medium ${
                  result.mode === "llm"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                    : "border-amber-200 bg-amber-50 text-amber-800"
                }`}
              >
                {result.mode === "llm" ? "视觉模型提取" : "规则/回退草稿"}
              </span>
              {result.model_name && <span className="font-mono">{result.model_name}</span>}
              <span className="font-mono">{result.latency_ms} ms</span>
            </div>
            {result.fallback_reason && (
              <span className="text-amber-700">回退原因：{result.fallback_reason}</span>
            )}
          </div>

          {previews.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {previews.map((src, idx) => (
                <img
                  key={idx}
                  src={src}
                  alt={fileNames[idx] || `uploaded-${idx + 1}`}
                  className="h-20 w-auto rounded border border-slate-200 object-contain bg-slate-50"
                />
              ))}
            </div>
          )}

          {result.warnings.length > 0 && (
            <div className="rounded-lg border border-rose-200 bg-rose-50/70 p-2.5 text-[11px] text-rose-800 space-y-1">
              <div className="font-semibold">识别风险与核验提醒：</div>
              {result.warnings.map((w, i) => (
                <div key={i}>• {w}</div>
              ))}
            </div>
          )}

          {result.confidence_notes.length > 0 && (
            <div className="rounded-lg border border-sky-200 bg-sky-50/60 p-2.5 text-[11px] text-sky-900 space-y-0.5">
              {result.confidence_notes.map((n, i) => (
                <div key={i}>• {n}</div>
              ))}
            </div>
          )}

          {/* Editable Extracted Fields */}
          <div className="space-y-2">
            <div className="font-semibold text-slate-800">可人工修正字段：</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {displayKeys.map((key) => {
                const label = KNOWN_FIELD_LABELS[key] || key;
                const val = editedFields[key];
                const isWide =
                  key === "notes" ||
                  key === "charter_restrictions" ||
                  key === "charter_restriction_flags" ||
                  key === "excluded_majors";
                return (
                  <label key={key} className={`block ${isWide ? "sm:col-span-2" : ""}`}>
                    <span className="text-[11px] text-slate-600">{label}</span>
                    <input
                      type={NUMERIC_KEYS.has(key) ? "number" : "text"}
                      value={formatFieldForInput(key, val)}
                      onChange={(e) => handleFieldChange(key, e.target.value)}
                      placeholder={`核对或补充 ${label}`}
                      className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                    />
                  </label>
                );
              })}
            </div>

            {/* Editable subject_scores */}
            {(activeDocType === "score_report" || Object.keys(subjectScoresObj).length > 0) && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 space-y-2">
                <div className="text-[11px] font-semibold text-slate-700">单科成绩明细（可选核对）：</div>
                {Object.keys(subjectScoresObj).length > 0 && (
                  <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
                    {Object.entries(subjectScoresObj).map(([subj, val]) => (
                      <div key={subj} className="flex items-center gap-1 rounded border border-slate-200 bg-white px-1.5 py-1">
                        <span className="text-[11px] font-medium text-slate-700 shrink-0">{subj}</span>
                        <input
                          type="number"
                          value={String(val ?? "")}
                          onChange={(e) => handleSubjectScoreChange(subj, e.target.value)}
                          className="w-full min-w-0 border-0 bg-transparent text-right font-mono text-xs focus:outline-none"
                        />
                        <button
                          type="button"
                          onClick={() => handleRemoveSubjectScore(subj)}
                          title={`移除 ${subj}`}
                          className="text-slate-400 hover:text-rose-600"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                <div className="flex items-center gap-1.5">
                  <input
                    type="text"
                    value={newSubjName}
                    onChange={(e) => setNewSubjName(e.target.value)}
                    placeholder="科目如 语文"
                    className="w-24 rounded border border-slate-300 bg-white px-2 py-1 text-[11px]"
                  />
                  <input
                    type="number"
                    value={newSubjScore}
                    onChange={(e) => setNewSubjScore(e.target.value)}
                    placeholder="分数"
                    className="w-20 rounded border border-slate-300 bg-white px-2 py-1 text-[11px]"
                  />
                  <button
                    type="button"
                    onClick={handleAddSubjectScore}
                    className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                  >
                    + 添加单科
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Verbatim Quotes */}
          {result.quotes.length > 0 && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 space-y-1 text-[11px]">
              <div className="font-semibold text-slate-700">原文引文核对（Quotes）：</div>
              {result.quotes.map((q, idx) => (
                <div key={idx} className="rounded bg-white border border-slate-100 px-2 py-1 text-slate-700">
                  “{q}”
                </div>
              ))}
            </div>
          )}

          {result.raw_text_excerpt && (
            <details className="text-[11px] text-slate-600">
              <summary className="cursor-pointer font-medium text-slate-700">查看识别文本摘要</summary>
              <pre className="mt-1 max-h-32 overflow-y-auto whitespace-pre-wrap rounded border border-slate-200 bg-slate-50 p-2 font-mono text-[10px]">
                {result.raw_text_excerpt}
              </pre>
            </details>
          )}

          {result.draft_evidence_card && (
            <div className="rounded border border-indigo-200 bg-indigo-50/50 px-2.5 py-1.5 text-[11px] text-indigo-900">
              草稿证据卡：[{result.draft_evidence_card.kind}] {result.draft_evidence_card.claim}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2 pt-1 border-t border-slate-100">
            <button
              type="button"
              onClick={resetDraft}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
            >
              <X className="h-3.5 w-3.5" />
              放弃
            </button>
            <button
              type="button"
              onClick={handleConfirmApply}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
            >
              <Check className="h-3.5 w-3.5" />
              确认无误并填入
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
