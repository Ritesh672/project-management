import { X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";

/**
 * A native modal <dialog>: the browser keeps keyboard focus inside and makes the page behind
 * inert. Escape and a click on the backdrop close it; focus goes to the first field on open
 * and back to whatever opened it on close (or to the page, if that is no longer there).
 */
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    dialog.showModal();
    const first = dialog.querySelector<HTMLElement>("input, select, textarea");
    (first ?? dialog).focus();
    return () => {
      dialog.close();
      // back to what opened it, or to the page if that has gone (a row that left its list)
      if (opener?.isConnected) opener.focus();
      else document.getElementById("content")?.focus();
    };
  }, []);

  return (
    <dialog
      ref={ref}
      className="modal"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault(); // React state decides when it closes, so it unmounts cleanly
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
