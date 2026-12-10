import React, { useState } from "react";
import type { OutlineItem } from "../types";

interface OutlineTreeProps {
  outline: OutlineItem[];
}

export const OutlineTree: React.FC<OutlineTreeProps> = ({ outline }) => {
  const [collapsed, setCollapsed] = useState(false);

  if (outline.length === 0) {
    return (
      <div className="text-sm text-gray-500 italic">
        No headings detected in this document.
      </div>
    );
  }

  return (
    <div className="border border-[#E5E7EB] rounded-xl bg-[#F3F4F6]/60 p-4">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-sm font-semibold text-[#1F2937]">
          Detected Outline ({outline.length})
        </h3>
        <button
          type="button"
          onClick={() => setCollapsed((c) => !c)}
          className="text-xs font-medium text-[#7A1F2B] hover:text-[#5E1722] cursor-pointer"
        >
          {collapsed ? "Expand" : "Collapse"}
        </button>
      </div>
      {!collapsed && (
        <ul className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
          {outline.map((item, idx) => {
            const indent = Math.max(0, item.level - 1) * 16;
            const lowConf = item.confidence < 0.7;
            return (
              <li
                key={`${idx}-${item.text}`}
                style={{ paddingLeft: `${indent}px` }}
                className="flex items-center justify-between gap-2 text-sm py-0.5"
              >
                <div className="flex items-center gap-2 min-w-0">
                  <span className="text-xs font-mono text-gray-400 shrink-0">
                    H{item.level}
                  </span>
                  <span className="truncate text-[#1F2937]">{item.text}</span>
                  {lowConf && (
                    <span className="text-[11px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 shrink-0">
                      low confidence ({Math.round(item.confidence * 100)}%)
                    </span>
                  )}
                </div>
                {item.page !== null && (
                  <span className="text-xs text-gray-400 shrink-0">p.{item.page}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
};
