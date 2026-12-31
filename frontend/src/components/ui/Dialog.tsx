import { X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";

/**
 * A native modal <dialog>: the browser keeps keyboard focus inside and makes the page behind
 * inert. Escape and a click on the backdrop close it; focus goes to the first field on open
 * (unless it's in a `data-later` part, as a task's comment box is) and back to whatever opened it
 * on close (or to the page, if that is no longer there). `wide` makes room for two columns.
 */
export function Dialog({
  title,
  wide = false,
  onClose,
  children,
}: {
  title: string;
  wide?: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    dialog.showModal();
    const first = dialog.querySelector<HTMLElement>(":is(input, select, textarea):not([data-later] *)");
    (first ?? dialog).focus();
    return () => {
      dialog.close();
      // back to what opened it, or to the page if that has gone (a row that left its list) or a
      // link opened it, leaving nothing focused
      if (opener?.isConnected && opener !== document.body) opener.focus();
      else document.getElementById("content")?.focus();
    };
  }, []);

  return (
    <dialog
      ref={ref}
      className={wide ? "modal modal-wide" : "modal"}
      aria-labelledby={titleId}
      onCancel={(event) => {
        // React hands on a dialog's events to the one it opened over: each answers only its own
        if (event.target !== event.currentTarget) return;
        if (!event.cancelable) return; // the browser closes it whatever we say: onClose answers that
        event.preventDefault(); // React state decides when it closes, so it unmounts cleanly
        close.current();
      }}
      onClose={(event) => {
        if (event.target !== event.currentTarget) return;
        // A second Escape with nothing typed in between can't be refused in Chrome, even if the first
        // was answered with "stay": show it again and ask again, so state and screen agree.
        if (!ref.current || ref.current.open) return;
        ref.current.showModal();
        close.current();
      }}
      onMouseDown={(event) => {
        // Close on the backdrop only: outside the dialog's box (its scrollbar is inside it).
        const box = ref.current?.getBoundingClientRect();
        const outside =
          !!box &&
          (event.clientX < box.left ||
            event.clientX > box.right ||
            event.clientY < box.top ||
            event.clientY > box.bottom);
        if (event.target === ref.current && outside) close.current();
      }}
    >
      <div className="modal-body">
        <div className="modal-head">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="icon-button" onClick={() => close.current()} aria-label="Close">
            <X size={18} />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
