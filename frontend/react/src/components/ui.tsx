import { useEffect, useId, useRef, type ReactNode } from "react";
import { IconAlert, IconInfo, IconX } from "./icons";

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Focus trap, Escape to close, and focus returned to the opener on close. */
function useDialogBehaviour(onClose: () => void, closable: boolean) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  const closableRef = useRef(closable);
  closableRef.current = closable;
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const node = ref.current;
    const first = node?.querySelector<HTMLElement>("[data-autofocus]") || node?.querySelector<HTMLElement>(FOCUSABLE);
    first?.focus();
    function onKey(event: KeyboardEvent) {
      if (!node) return;
      // An open combobox list inside the dialog takes Escape first.
      const insideOpenList = (event.target as HTMLElement | null)?.closest?.('[aria-expanded="true"]');
      if (event.key === "Escape" && closableRef.current && !insideOpenList) {
        event.stopPropagation();
        closeRef.current();
      }
      if (event.key === "Tab") {
        const items = [...node.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(item => item.offsetParent !== null);
        if (!items.length) return;
        const firstItem = items[0];
        const lastItem = items[items.length - 1];
        if (event.shiftKey && document.activeElement === firstItem) { event.preventDefault(); lastItem.focus(); }
        else if (!event.shiftKey && document.activeElement === lastItem) { event.preventDefault(); firstItem.focus(); }
      }
    }
    node?.addEventListener("keydown", onKey);
    return () => {
      node?.removeEventListener("keydown", onKey);
      if (opener && document.contains(opener)) opener.focus({ preventScroll: true });
    };
  }, []);
  return ref;
}

interface OverlayProps {
  title: ReactNode;
  subtitle?: ReactNode;
  onClose: () => void;
  /** False while a request is in flight: Escape, backdrop and × do nothing. */
  closable?: boolean;
  footer?: ReactNode;
  children: ReactNode;
  size?: "md" | "lg" | "xl" | "full";
  as?: "dialog" | "drawer";
  wide?: boolean;
  headExtra?: ReactNode;
  onSubmit?: (event: React.FormEvent<HTMLFormElement>) => void;
}

export function Overlay({ title, subtitle, onClose, closable = true, footer, children, size = "md", as = "dialog", wide, headExtra, onSubmit }: OverlayProps) {
  const ref = useDialogBehaviour(onClose, closable);
  const titleId = useId();
  const panelClass = as === "drawer" ? `drawer${wide ? " wide" : ""}` : `dialog${size === "md" ? "" : ` ${size}`}`;
  const inner = (
    <>
      <div className="dialog-head">
        <div>
          <h2 id={titleId}>{title}</h2>
          {subtitle ? <p>{subtitle}</p> : null}
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          {headExtra}
          <button type="button" className="btn ghost icon sm" onClick={() => closable && onClose()} disabled={!closable} aria-label="Close">
            <IconX />
          </button>
        </div>
      </div>
      <div className="dialog-body">{children}</div>
      {footer ? <div className="dialog-foot">{footer}</div> : null}
    </>
  );
  return (
    <div className={`overlay${as === "drawer" ? " right" : ""}`} onMouseDown={event => { if (event.target === event.currentTarget && closable) onClose(); }}>
      <div ref={ref} className={panelClass} role="dialog" aria-modal="true" aria-labelledby={titleId}>
        {onSubmit ? <form onSubmit={onSubmit} noValidate style={{ display: "contents" }}>{inner}</form> : inner}
      </div>
    </div>
  );
}

export function Field({ label, hint, children, wide }: { label: ReactNode; hint?: ReactNode; children: ReactNode; wide?: boolean }) {
  return (
    <label className={`field${wide ? " wide" : ""}`}>
      <span>{label}</span>
      {children}
      {hint ? <small>{hint}</small> : null}
    </label>
  );
}

export function Alert({ tone = "error", children }: { tone?: "error" | "info" | "warn"; children: ReactNode }) {
  if (!children) return null;
  return (
    <div className={`alert ${tone}`} role={tone === "error" ? "alert" : "status"}>
      {tone === "info" ? <IconInfo size={16} /> : <IconAlert size={16} />}
      <div>{children}</div>
    </div>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label, className = "", disabled }: {
  value: T; options: { value: T; label: ReactNode; disabled?: boolean }[]; onChange: (value: T) => void; label: string; className?: string; disabled?: boolean;
}) {
  return (
    <div className={`segmented ${className}`} role="group" aria-label={label}>
      {options.map(option => (
        <button key={option.value} type="button" data-mode={option.value} aria-pressed={value === option.value}
          disabled={disabled || option.disabled} onClick={() => onChange(option.value)}>{option.label}</button>
      ))}
    </div>
  );
}

export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (value: boolean) => void; label: string; disabled?: boolean }) {
  return <button type="button" role="switch" className="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)} />;
}

export const ModeBadge = ({ live, children }: { live: boolean; children?: ReactNode }) => (
  <span className={`badge ${live ? "live" : "paper"}`}>{live ? <span className="dot bad" /> : null}{children ?? (live ? "LIVE" : "PAPER")}</span>
);

export const Spinner = () => <span className="spinner" aria-hidden="true" />;
