import { CheckCircle2, CircleAlert, LoaderCircle, PauseCircle, ShieldCheck } from "lucide-react";
import type { UserHarnessStatus } from "./userFlow";

const statusCopy: Record<UserHarnessStatus, { label: string; detail: string }> = {
  starting: { label: "正在建立证据链", detail: "正在为这次分析保存可追踪的运行记录。" },
  pending: { label: "已排队", detail: "分析已接收，正在准备证据与校验步骤。" },
  running: { label: "正在整理证据", detail: "系统正在按顺序执行分析，并保留每一步的依据。" },
  paused: { label: "已暂停", detail: "这次分析暂时停下，稍后可以从当前步骤继续。" },
  waiting_human: { label: "需要人工复核", detail: "有一项信息需要顾问确认，确认后会继续推进。" },
  completed: { label: "证据链已完成", detail: "运行记录已保存，后续结果可以继续复核和回放。" },
  blocked: { label: "暂时无法继续", detail: "证据条件还不完整，系统不会把假设写成确定结论。" },
  failed: { label: "运行遇到问题", detail: "不影响原有分析结果，已保留失败位置供排查。" },
  cancelled: { label: "已取消", detail: "本次后台运行已停止，原有分析流程不受影响。" },
  unavailable: { label: "记录服务暂不可用", detail: "当前分析仍按原有流程继续，运行记录会在服务恢复后重新接入。" },
};

function StatusIcon({ status }: { status: UserHarnessStatus }) {
  if (status === "completed") return <CheckCircle2 size={18} aria-hidden="true" />;
  if (status === "blocked" || status === "failed" || status === "unavailable") {
    return <CircleAlert size={18} aria-hidden="true" />;
  }
  if (status === "paused" || status === "waiting_human") return <PauseCircle size={18} aria-hidden="true" />;
  return <LoaderCircle className="animate-spin" size={18} aria-hidden="true" />;
}

export function UserRunStatus({ status }: { status: UserHarnessStatus }) {
  const copy = statusCopy[status];
  const isGood = status === "completed";
  const isWarning = status === "waiting_human" || status === "blocked" || status === "failed" || status === "unavailable";

  return (
    <section
      aria-live="polite"
      className={`flex items-start gap-3 border px-4 py-3 ${
        isGood
          ? "border-emerald-200 bg-emerald-50 text-emerald-950"
          : isWarning
            ? "border-amber-200 bg-amber-50 text-amber-950"
            : "border-[#C8D8EA] bg-[#F8FBFF] text-[#102033]"
      }`}
    >
      <span className="mt-0.5 shrink-0" aria-hidden="true"><StatusIcon status={status} /></span>
      <div className="min-w-0">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <ShieldCheck size={15} aria-hidden="true" />
          <span>{copy.label}</span>
        </div>
        <p className="mt-1 text-xs leading-5 opacity-80">{copy.detail}</p>
      </div>
    </section>
  );
}
