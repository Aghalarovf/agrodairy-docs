"use client";

import React from "react";

export type DashboardToolId = "merge" | "images" | "protect" | "office-to-pdf" | "split" | "organize";

interface AnimatedToolIconProps {
  toolId: DashboardToolId;
}

export function AnimatedToolIcon({ toolId }: AnimatedToolIconProps) {
  switch (toolId) {
    case "merge":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5 overflow-visible">
          <path d="M12 3 3 7.5 12 12l9-4.5L12 3Z" className="anim-merge-top" />
          <path d="m3 12 9 4.5 9-4.5" className="anim-merge-mid" />
          <path d="m3 16.5 9 4.5 9-4.5" className="anim-merge-bot" />
        </svg>
      );

    case "images":
      return (
        <div className="relative flex h-5 w-5 items-center justify-center">
          {/* Image icon (frame + sun + mountain) */}
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.9"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="anim-img-face h-5 w-5"
          >
            <rect x="3" y="3" width="18" height="18" rx="2.2" />
            <circle cx="8.5" cy="8.5" r="1.6" />
            <path d="m21 15-4.5-4.5a1.5 1.5 0 0 0-2.1 0L6 19" />
          </svg>
          {/* PDF document icon (folded corner + text lines) */}
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.9"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="anim-pdf-face absolute inset-0 h-5 w-5 opacity-0"
          >
            <path d="M14.5 2.5H6.5A2 2 0 0 0 4.5 4.5v15a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V7.5l-5-5Z" />
            <path d="M14.5 2.5v5h5" />
            <path d="M8.5 12.5h7M8.5 16h5" />
          </svg>
        </div>
      );

    case "protect":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5 overflow-visible">
          <g className="anim-shield" style={{ transformOrigin: "12px 12px" }}>
            <path d="M12 2.8 4.5 6v5.4c0 4.6 3.2 8.7 7.5 9.8 4.3-1.1 7.5-5.2 7.5-9.8V6L12 2.8Z" />
            <path
              d="M8.8 12.2 11 14.4 15.4 9.8"
              className="anim-shield-check"
              style={{ strokeDasharray: 18, strokeDashoffset: 18, opacity: 0 }}
            />
          </g>
        </svg>
      );

    case "office-to-pdf":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5 overflow-visible">
          <path d="M14 2.5H6.5A2 2 0 0 0 4.5 4.5v15a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V8l-5.5-5.5Z" />
          <path d="M14 2.5V8h5.5" />
          <g className="anim-office-arrow" style={{ transformOrigin: "12px 14.5px" }}>
            <path d="M8.5 14.5h7" />
            <path d="M12.8 11.8 15.5 14.5l-2.7 2.7" />
          </g>
        </svg>
      );

    case "split":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5 overflow-visible">
          <g className="anim-scissor-top" style={{ transformOrigin: "11px 12px" }}>
            <circle cx="6.2" cy="7" r="2.6" />
            <path d="M8.2 8.8 19.5 17.2" />
          </g>
          <g className="anim-scissor-bottom" style={{ transformOrigin: "11px 12px" }}>
            <circle cx="6.2" cy="17" r="2.6" />
            <path d="M8.2 15.2 19.5 6.8" />
          </g>
          <circle cx="11" cy="12" r="0.9" fill="currentColor" stroke="none" />
        </svg>
      );

    case "organize":
      return (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5 overflow-visible">
          <path
            d="M4 19.5c2.5-2.2 4.5 1.2 7-.4s4.5-1.4 8.5-.1"
            className="anim-pen-trail"
            style={{ strokeDasharray: 24, strokeDashoffset: 24, opacity: 0 }}
          />
          <g className="anim-pen" style={{ transformOrigin: "6px 17px" }}>
            <path d="M4.5 17.5 6 12.8 14.2 4.6a1.7 1.7 0 0 1 2.4 2.4L8.4 15.2l-3.9 2.3Z" />
            <path d="m12.5 6.3 2.4 2.4" strokeWidth="1.5" />
          </g>
        </svg>
      );
  }
}
