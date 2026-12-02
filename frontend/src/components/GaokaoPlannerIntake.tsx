import { useState } from "react";
import { ArrowLeft, ArrowRight, Check, Compass, GraduationCap, MapPin, SlidersHorizontal } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { StudentCareerProfile } from "@/components/StudentCareerProfile";
import {
  isCareerAssessmentComplete,
  type CareerAssessmentPayload,
} from "@/lib/careerAssessment";

export interface PlannerSubmission {
  message: string;
  score?: number;
  rank?: number;
  subject_group?: string;
  scores?: Record<string, number>;
  delivery_profile?: {
    score: number;
    rank?: number;
    subject_group: string;
    preferred_cities: string[];
    preferred_majors: string[];
    blacklist_majors: string[];
    risk_tolerance: string;
    school_major_preference: string;
    subject_scores?: Record<string, number>;
    career_assessment?: CareerAssessmentPayload;
  };
}

interface GaokaoPlannerIntakeProps {
  onSubmit: (data: PlannerSubmission) => void;
}

const splitList = (value: string) => value
  .split(/[,，、\s]+/)
  .map((item) => item.trim())
  .filter(Boolean);

const steps = [
  { number: 1, title: "基础资料", detail: "分数、位次和选科", icon: GraduationCap },
  { number: 2, title: "你的偏好", detail: "城市、专业和风险", icon: MapPin },
  { number: 3, title: "补充资料", detail: "学科与职业兴趣", icon: SlidersHorizontal },
];

export function GaokaoPlannerIntake({ onSubmit }: GaokaoPlannerIntakeProps) {
  const [step, setStep] = useState(1);
  const [totalScore, setTotalScore] = useState("");
  const [rank, setRank] = useState("");
  const [subjectGroup, setSubjectGroup] = useState("物理");
  const [preferredCities, setPreferredCities] = useState("");
  const [preferredMajors, setPreferredMajors] = useState("");
  const [blacklistMajors, setBlacklistMajors] = useState("");
  const [riskTolerance, setRiskTolerance] = useState("balanced");
  const [chinese, setChinese] = useState("");
  const [math, setMath] = useState("");
  const [english, setEnglish] = useState("");
  const [physics, setPhysics] = useState("");
  const [chemistry, setChemistry] = useState("");
  const [biology, setBiology] = useState("");
  const [politics, setPolitics] = useState("");
  const [history, setHistory] = useState("");
  const [geography, setGeography] = useState("");
  const [careerAssessment, setCareerAssessment] = useState<CareerAssessmentPayload>({
    mode: "skip",
    answers: {},
    career_values: [],
  });
  const [error, setError] = useState("");

  const collectScores = () => {
    const values: Record<string, string> = {
      chinese, math, english,
      ...(subjectGroup === "物理" ? { physics, chemistry, biology } : { politics, history, geography }),
    };
    const scores = Object.fromEntries(
      Object.entries(values)
        .filter(([, value]) => value.trim())
        .map(([key, value]) => [key, Number(value)]),
    );
    return Object.keys(scores).length ? scores : undefined;
  };

  const submitPlan = () => {
    if (!totalScore || !rank) {
      setError("先填写高考总分和全省位次，其他资料可以稍后补充。" );
      setStep(1);
      return;
    }
    if (!isCareerAssessmentComplete(careerAssessment)) {
      setError("职业兴趣测评还没有完成，可以选择“暂不测评”后继续。" );
      setStep(3);
      return;
    }
    setError("");
    const score = Number(totalScore);
    const nextRank = Number(rank);
    const scores = collectScores();
    const riskLabel = riskTolerance === "conservative" ? "保守" : riskTolerance === "aggressive" ? "进取" : "平衡";
    const message = [
      "我的高考志愿规划资料如下：",
      `总分：${score}`,
      `全省位次：${nextRank}`,
      `选科：${subjectGroup}`,
      preferredMajors ? `偏好专业：${preferredMajors}` : "",
      blacklistMajors ? `不考虑专业：${blacklistMajors}` : "",
      preferredCities ? `偏好城市：${preferredCities}` : "",
      `风险偏好：${riskLabel}`,
    ].filter(Boolean).join("\n");

    onSubmit({
      message,
      score,
      rank: nextRank,
      subject_group: subjectGroup,
      scores,
      delivery_profile: {
        score,
        rank: nextRank,
        subject_group: subjectGroup,
        preferred_cities: splitList(preferredCities),
        preferred_majors: splitList(preferredMajors),
        blacklist_majors: splitList(blacklistMajors),
        risk_tolerance: riskTolerance,
        school_major_preference: "unknown",
        subject_scores: scores,
        career_assessment: careerAssessment,
      },
    });
  };

  const nextStep = () => {
    if (step === 1 && (!totalScore || !rank)) {
      setError("先填写高考总分和全省位次，其他资料可以稍后补充。" );
      return;
    }
    setError("");
    setStep((current) => Math.min(3, current + 1));
  };

  return (
    <section className="overflow-hidden border border-[#D7DED8] bg-[#FCFCF8]" aria-labelledby="planner-intake-title">
      <div className="border-b border-[#D7DED8] bg-[#F1F5EF] px-5 py-6 sm:px-8">
        <div className="flex items-start gap-3">
          <div className="mt-1 flex h-10 w-10 shrink-0 items-center justify-center bg-[#102033] text-white">
            <Compass size={19} aria-hidden="true" />
          </div>
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#6D776F]">2026 志愿规划</p>
            <h2 id="planner-intake-title" className="mt-2 text-2xl font-semibold tracking-normal text-[#102033] sm:text-3xl">
              先建立你的方案，再逐步补充资料
            </h2>
            <p className="mt-2 max-w-2xl text-sm leading-6 text-[#58665C]">
              先填分数和位次就能开始。城市、专业和职业兴趣可以在后面补充，不需要一次想清楚。
            </p>
          </div>
        </div>
      </div>

      <div className="grid lg:grid-cols-[220px_minmax(0,1fr)]">
        <aside className="border-b border-[#D7DED8] bg-[#F7F8F3] p-4 lg:border-b-0 lg:border-r sm:p-5">
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#6D776F]">当前方案</p>
          <p className="mt-2 text-lg font-semibold text-[#102033]">2026 志愿规划</p>
          <div className="mt-6 space-y-2" aria-label="资料填写进度">
            {steps.map((item) => {
              const Icon = item.icon;
              const active = step === item.number;
              const complete = step > item.number;
              return (
                <button
                  key={item.number}
                  type="button"
                  onClick={() => item.number <= step && setStep(item.number)}
                  className={`flex w-full items-start gap-3 border p-3 text-left transition-colors ${
                    active ? "border-[#1F5E99] bg-white" : "border-transparent hover:border-[#D7DED8]"
                  }`}
                  aria-current={active ? "step" : undefined}
                >
                  <span className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center ${complete ? "bg-[#0F766E] text-white" : active ? "bg-[#1F5E99] text-white" : "bg-[#E5EAE2] text-[#6D776F]"}`}>
                    {complete ? <Check size={15} aria-hidden="true" /> : <Icon size={15} aria-hidden="true" />}
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-semibold text-[#102033]">{item.title}</span>
                    <span className="mt-0.5 block text-xs leading-5 text-[#6D776F]">{item.detail}</span>
                  </span>
                </button>
              );
            })}
          </div>
          <div className="mt-6 border-t border-[#D7DED8] pt-4 text-xs leading-5 text-[#6D776F]">
            当前只需要完成基础资料。后面的信息会帮助我们调整候选，但不会阻止你开始分析。
          </div>
        </aside>

        <form
          className="min-w-0 p-5 sm:p-8"
          onSubmit={(event) => {
            event.preventDefault();
            if (step < 3) nextStep();
            else submitPlan();
          }}
        >
          {step === 1 && (
            <div className="space-y-6">
              <div>
                <p className="text-sm font-semibold text-[#1F5E99]">第一步 / 先让方案跑起来</p>
                <h3 className="mt-2 text-xl font-semibold text-[#102033]">你的成绩资料</h3>
                <p className="mt-2 text-sm leading-6 text-[#58665C]">总分和位次是第一版方案最重要的两个依据。</p>
              </div>
              <div className="grid gap-5 sm:grid-cols-3">
                <div className="space-y-2">
                  <Label htmlFor="totalScore" className="text-[#334239]">高考总分 <span className="text-[#C14E2A]">*</span></Label>
                  <Input id="totalScore" type="number" min="0" max="900" placeholder="例如 620" value={totalScore} onChange={(event) => setTotalScore(event.target.value)} required className="h-12 rounded-none border-[#C6D0C6] bg-white text-[#102033]" />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="rank" className="text-[#334239]">全省位次 <span className="text-[#C14E2A]">*</span></Label>
                  <Input id="rank" type="number" min="1" placeholder="例如 12000" value={rank} onChange={(event) => setRank(event.target.value)} required className="h-12 rounded-none border-[#C6D0C6] bg-white text-[#102033]" />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="subject-group" className="text-[#334239]">选科组合</Label>
                  <Select value={subjectGroup} onValueChange={setSubjectGroup}>
                    <SelectTrigger id="subject-group" className="h-12 rounded-none border-[#C6D0C6] bg-white text-[#102033]"><SelectValue /></SelectTrigger>
                    <SelectContent className="rounded-none border-[#C6D0C6] bg-white text-[#102033]">
                      <SelectItem value="物理">物理类</SelectItem>
                      <SelectItem value="历史">历史类</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              </div>
              <div className="border-l-2 border-[#C14E2A] bg-[#FFF8F1] px-4 py-3 text-sm leading-6 text-[#6B4A35]">
                你可以先用估算位次开始，之后再回到方案里更新。系统不会把估算结果当成确定录取结论。
              </div>
            </div>
          )}

          {step === 2 && (
            <div className="space-y-6">
              <div>
                <p className="text-sm font-semibold text-[#1F5E99]">第二步 / 让方案更像你</p>
                <h3 className="mt-2 text-xl font-semibold text-[#102033]">偏好和边界</h3>
                <p className="mt-2 text-sm leading-6 text-[#58665C]">这些信息都是可选的。留空也可以先看一版基础候选。</p>
              </div>
              <div className="space-y-5">
                <div className="space-y-2">
                  <Label htmlFor="preferredMajors" className="text-[#334239]">想了解的专业方向</Label>
                  <Input id="preferredMajors" placeholder="例如 计算机、临床医学、设计" value={preferredMajors} onChange={(event) => setPreferredMajors(event.target.value)} className="h-12 rounded-none border-[#C6D0C6] bg-white text-[#102033]" />
                </div>
                <div className="grid gap-5 sm:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="preferredCities" className="text-[#334239]">偏好城市 / 地区</Label>
                    <Input id="preferredCities" placeholder="例如 北京、上海、广东" value={preferredCities} onChange={(event) => setPreferredCities(event.target.value)} className="h-12 rounded-none border-[#C6D0C6] bg-white text-[#102033]" />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="blacklistMajors" className="text-[#334239]">不考虑的专业</Label>
                    <Input id="blacklistMajors" placeholder="可以留空" value={blacklistMajors} onChange={(event) => setBlacklistMajors(event.target.value)} className="h-12 rounded-none border-[#C6D0C6] bg-white text-[#102033]" />
                  </div>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="risk" className="text-[#334239]">你更在意哪种结果</Label>
                  <Select value={riskTolerance} onValueChange={setRiskTolerance}>
                    <SelectTrigger id="risk" className="h-12 rounded-none border-[#C6D0C6] bg-white text-[#102033]"><SelectValue /></SelectTrigger>
                    <SelectContent className="rounded-none border-[#C6D0C6] bg-white text-[#102033]">
                      <SelectItem value="conservative">稳妥优先</SelectItem>
                      <SelectItem value="balanced">冲稳平衡</SelectItem>
                      <SelectItem value="aggressive">愿意尝试更高目标</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="space-y-6">
              <div>
                <p className="text-sm font-semibold text-[#1F5E99]">第三步 / 可选补充</p>
                <h3 className="mt-2 text-xl font-semibold text-[#102033]">让专业建议更贴近你</h3>
                <p className="mt-2 text-sm leading-6 text-[#58665C]">可以补充单科成绩和职业兴趣，也可以暂时跳过。</p>
              </div>
              <section className="border border-[#D7DED8] bg-white p-4 sm:p-5" aria-labelledby="subject-scores-title">
                <h4 id="subject-scores-title" className="font-semibold text-[#102033]">各科成绩 <span className="font-normal text-[#6D776F]">（可选）</span></h4>
                <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3">
                  {[
                    ["chinese", "语文", chinese, setChinese], ["math", "数学", math, setMath], ["english", "英语", english, setEnglish],
                    ...(subjectGroup === "物理" ? [["physics", "物理", physics, setPhysics], ["chemistry", "化学", chemistry, setChemistry], ["biology", "生物", biology, setBiology]] : [["history", "历史", history, setHistory], ["politics", "政治", politics, setPolitics], ["geography", "地理", geography, setGeography]]),
                  ].map(([id, label, value, setter]) => (
                    <div key={id as string} className="space-y-2">
                      <Label htmlFor={id as string} className="text-sm text-[#334239]">{label as string}</Label>
                      <Input id={id as string} type="number" min="0" value={value as string} onChange={(event) => (setter as (value: string) => void)(event.target.value)} className="h-11 rounded-none border-[#C6D0C6] bg-white text-[#102033]" />
                    </div>
                  ))}
                </div>
              </section>
              <StudentCareerProfile value={careerAssessment} onChange={setCareerAssessment} showValidation={Boolean(error)} />
            </div>
          )}

          {error && <p className="mt-5 border border-[#E6B8A6] bg-[#FFF4EF] px-4 py-3 text-sm text-[#8B3A20]" role="alert">{error}</p>}

          <div className="mt-8 flex flex-col-reverse gap-3 border-t border-[#D7DED8] pt-5 sm:flex-row sm:items-center sm:justify-between">
            <button type="button" onClick={() => { setError(""); setStep((current) => Math.max(1, current - 1)); }} disabled={step === 1} className="inline-flex h-11 items-center justify-center gap-2 border border-[#C6D0C6] px-4 text-sm font-semibold text-[#334239] transition hover:bg-[#F1F5EF] disabled:invisible">
              <ArrowLeft size={16} aria-hidden="true" /> 上一步
            </button>
            <div className="flex flex-col gap-3 sm:flex-row">
              {step === 2 && <button type="button" onClick={submitPlan} className="h-11 border border-[#1F5E99] px-4 text-sm font-semibold text-[#1F5E99] transition hover:bg-[#EEF5FB]">跳过补充，先生成方案</button>}
              {step < 3 ? (
                <button type="submit" className="inline-flex h-11 items-center justify-center gap-2 bg-[#1F5E99] px-5 text-sm font-semibold text-white transition hover:bg-[#164A7A]">下一步：{step === 1 ? "填写偏好" : "补充资料"}<ArrowRight size={16} aria-hidden="true" /></button>
              ) : (
                <button type="submit" className="inline-flex h-11 items-center justify-center gap-2 bg-[#1F5E99] px-5 text-sm font-semibold text-white transition hover:bg-[#164A7A]"><Compass size={16} aria-hidden="true" /> 生成我的方案</button>
              )}
            </div>
          </div>
        </form>
      </div>
    </section>
  );
}
