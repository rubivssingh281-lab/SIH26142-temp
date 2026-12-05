"use client";

import { cn } from "@/lib/utils";

export function Logo({
  showText = true,
  onDark = false,
  size = "md",
}: {
  showText?: boolean;
  onDark?: boolean;
  size?: "md" | "lg";
}) {
  const isLg = size === "lg";
  return (
    <div className={cn("flex items-center", isLg ? "gap-3" : "gap-2.5")}>
      <img
        src="/brand-logo.png"
        alt="भू DRISTI"
        width={isLg ? 46 : 36}
        height={isLg ? 46 : 36}
        className={cn("shrink-0 select-none object-contain", isLg ? "h-11 w-11 sm:h-[46px] sm:w-[46px]" : "h-9 w-9")}
        draggable={false}
        // Falls back to the vector version only if brand-logo.png isn't present yet.
        onError={(e) => {
          const img = e.currentTarget;
          if (!img.src.endsWith("/brand-logo.svg")) img.src = "/brand-logo.svg";
        }}
      />
      {showText && (
        <div className="leading-tight min-w-0">
          <div className={cn("font-bold tracking-tight leading-none", isLg ? "text-[21px] sm:text-[22px]" : "text-[17px] font-semibold")}>
            <span className={onDark ? "text-white" : "text-ink"}>भू </span>
            <span className={onDark ? "text-white/85" : "text-primary"}>DRISTI</span>
          </div>
          <div className={cn(isLg ? "text-[11.5px] font-medium mt-1 whitespace-nowrap" : "text-[11px] -mt-0.5", onDark ? "text-white/60" : "text-muted")}>
            AI Super-Resolution Platform
          </div>
        </div>
      )}
    </div>
  );
}
