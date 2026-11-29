import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { PointerEvent } from "react";

type Range = { start: string; end: string };
type Drag = { row: HTMLTableRowElement; pointerId: number; anchor: string };

function dayAtPointer(event: PointerEvent<HTMLTableRowElement>): string | undefined {
  // Capture keeps events flowing outside the row, so hit-test the actual date.
  const cell = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLTableCellElement>("td[data-day]");
  return cell?.parentElement === event.currentTarget ? cell.dataset.day : undefined;
}

function inclusiveRange(anchor: string, day: string): Range {
  return anchor <= day ? { start: anchor, end: day } : { start: day, end: anchor };
}

export function useTimelinePlanning(enabled: boolean, editableIds: ReadonlySet<string>, onCommit: (id: string, range: Range) => void) {
  const [taskId, setTaskId] = useState<string | null>(null);
  const [preview, setPreview] = useState<Range | null>(null);
  const drag = useRef<Drag | null>(null);

  const release = useCallback(() => {
    const active = drag.current;
    drag.current = null;
    if (active?.row.hasPointerCapture(active.pointerId)) {
      active.row.releasePointerCapture(active.pointerId);
    }
  }, []);

  const cancel = useCallback(() => {
    release();
    setPreview(null);
    setTaskId(null);
  }, [release]);

  const armedId = taskId && enabled && editableIds.has(taskId) ? taskId : null;
  useLayoutEffect(() => {
    if (taskId && !armedId) cancel();
  }, [taskId, armedId, cancel]);

  useEffect(() => {
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && armedId) {
        event.preventDefault();
        cancel();
      }
    };
    const onVisibility = () => { if (document.visibilityState !== "visible") cancel(); };
    window.addEventListener("keydown", onEscape);
    window.addEventListener("blur", cancel);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("keydown", onEscape);
      window.removeEventListener("blur", cancel);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [armedId, cancel]);

  useLayoutEffect(() => release, [release]);

  const arm = (id: string) => {
    release();
    setPreview(null);
    setTaskId(id);
  };

  const rowEvents = (id: string) => ({
    onPointerDown(event: PointerEvent<HTMLTableRowElement>) {
      if (event.pointerType !== "mouse" || event.button !== 0 || !event.isPrimary || drag.current) return;
      const day = dayAtPointer(event);
      if (!day) return;
      event.preventDefault();
      const row = event.currentTarget;
      row.setPointerCapture(event.pointerId);
      drag.current = { row, pointerId: event.pointerId, anchor: day };
      setPreview({ start: day, end: day });
    },
    onPointerMove(event: PointerEvent<HTMLTableRowElement>) {
      const active = drag.current;
      if (!active || active.pointerId !== event.pointerId) return;
      // Mouse pointerup fires on the last button released, which may be a secondary button.
      if ((event.buttons & 1) === 0) { cancel(); return; }
      const day = dayAtPointer(event);
      setPreview(day ? inclusiveRange(active.anchor, day) : null);
    },
    onPointerUp(event: PointerEvent<HTMLTableRowElement>) {
      const active = drag.current;
      if (!active || active.pointerId !== event.pointerId) return;
      const day = dayAtPointer(event);
      if (event.button !== 0 || !day) { cancel(); return; }
      release();
      setPreview(null);
      onCommit(id, inclusiveRange(active.anchor, day));
    },
    onPointerCancel(event: PointerEvent<HTMLTableRowElement>) {
      if (drag.current?.pointerId === event.pointerId) cancel();
    },
    onLostPointerCapture(event: PointerEvent<HTMLTableRowElement>) {
      if (drag.current?.pointerId === event.pointerId) cancel();
    },
  });

  return { armedId, preview, arm, cancel, rowEvents };
}
