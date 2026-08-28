import Sparkline from "./Sparkline";
import {
  CHANNEL_COLORS,
  CHANNEL_LABELS,
  CHANNEL_SOURCES,
  ChannelKey,
  SUPPRESSION_DIVERGING,
  SignalFrame,
} from "../lib/signals";

/**
 * components/ChannelRow.tsx — one measured channel: its name, what produced
 * it, its current value, and a short trace.
 *
 * Split out of SignalPanel so the device view can lay the channels out in
 * their own column instead of stacking everything in one narrow card.
 *
 * The `diverging` variant exists for the suppression index specifically.
 * That channel is not a magnitude, it is a signed difference: positive means
 * the glove reads more tension than the camera can see, negative means the
 * reverse, and zero means the two channels agree. Drawing it in a single hue
 * threw the sign away — the number said it and the picture did not. It now
 * gets a warm/cool pair around a grey zero line, so the direction is legible
 * before you read the digits.
 */

interface ChannelRowProps {
  name: ChannelKey;
  frame: SignalFrame;
  history: SignalFrame[];
  threshold?: number;
  direction?: "above" | "below";
  diverging?: boolean;
}

const VALUE_OF: Record<ChannelKey, (f: SignalFrame) => number | null> = {
  hrv: (f) => f.hrv,
  clench: (f) => f.clench,
  fidget: (f) => f.fidget,
  composite: (f) => f.composite,
  pose: (f) => f.tensionPose,
  suppression: (f) => f.suppressionIndex,
};

export default function ChannelRow({
  name,
  frame,
  history,
  threshold,
  direction = "above",
  diverging = false,
}: ChannelRowProps) {
  const value = VALUE_OF[name](frame);
  const series = history.map(VALUE_OF[name]);

  // For the diverging channel the mark colour follows the SIGN of the current
  // value, not the channel identity.
  const color = diverging
    ? value !== null && value < 0
      ? SUPPRESSION_DIVERGING.negative
      : SUPPRESSION_DIVERGING.positive
    : CHANNEL_COLORS[name];

  return (
    <div className="py-2.5">
      <div className="flex items-baseline justify-between gap-3">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="h-2 w-2 rounded-full shrink-0" style={{ backgroundColor: color }} />
          <span className="text-xs font-medium text-ink truncate">{CHANNEL_LABELS[name]}</span>
        </div>
        {value === null ? (
          <span className="not-measured text-2xs shrink-0">not measured</span>
        ) : (
          <span className="tabular text-xs font-semibold text-ink shrink-0">
            {diverging && value > 0 ? "+" : ""}
            {value.toFixed(3)}
          </span>
        )}
      </div>
      <p className="text-2xs text-ink-3 mt-0.5 ml-3.5 leading-tight">{CHANNEL_SOURCES[name]}</p>
      <div className="mt-1">
        <Sparkline
          values={series}
          color={color}
          min={diverging ? -1 : 0}
          max={1}
          zeroLine={diverging}
          divergingColors={
            diverging
              ? { positive: SUPPRESSION_DIVERGING.positive, negative: SUPPRESSION_DIVERGING.negative }
              : undefined
          }
          threshold={threshold ?? null}
          thresholdDirection={direction}
          height={34}
        />
      </div>
    </div>
  );
}
