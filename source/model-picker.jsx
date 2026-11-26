import React, { useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

export function ModelPicker({ models, selected, onSelect, demo, disabled }) {
  const [open, setOpen] = useState(false);
  const button = useRef(null);
  const menu = useRef(null);
  const id = useId();

  useLayoutEffect(() => {
    if (disabled) { setOpen(false); return; }
    if (!open) return;
    function position() {
      const anchor = button.current.getBoundingClientRect();
      const width = Math.min(270, window.innerWidth - 24);
      const above = anchor.top > window.innerHeight - anchor.bottom;
      Object.assign(menu.current.style, {
        width: `${width}px`,
        left: `${Math.min(Math.max(12, anchor.right - width), window.innerWidth - width - 12)}px`,
        top: above ? "auto" : `${anchor.bottom + 8}px`,
        bottom: above ? `${window.innerHeight - anchor.top + 8}px` : "auto",
        maxHeight: `${(above ? anchor.top : window.innerHeight - anchor.bottom) - 16}px`,
      });
    }
    function dismiss(event) {
      if (!button.current.contains(event.target) && !menu.current.contains(event.target)) setOpen(false);
    }
    position();
    menu.current.querySelector('[aria-checked="true"]')?.focus({ preventScroll: true });
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, [open, disabled]);

  function close() {
    setOpen(false);
    button.current.focus({ preventScroll: true });
  }

  function navigate(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      close();
      return;
    }
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const options = Array.from(menu.current.querySelectorAll('[role="menuitemradio"]'));
    const index = options.indexOf(document.activeElement);
    const offset = event.key === "ArrowUp" ? -1 : 1;
    const next = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1
      : (index + offset + options.length) % options.length;
    options[next]?.focus();
  }

  return <>
    <button ref={button} type="button" className="model-trigger" aria-label={"选择模型：" + selected.label}
      disabled={disabled} aria-haspopup="menu" aria-expanded={open && !disabled} aria-controls={open && !disabled ? id : undefined}
      onClick={() => setOpen(value => !value)} onKeyDown={event => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          setOpen(true);
        } else if (event.key === "Escape" && open) close();
      }}><span>{selected.label}</span><span aria-hidden="true" className="model-chevron" /></button>
    {open && !disabled && createPortal(<div ref={menu} id={id} className="model-menu" role="menu" aria-label="模型选项" onKeyDown={navigate}>
      {demo && <p className="model-menu-note" role="presentation">切换模型将开启真实会话，并保留草稿和附件。</p>}
      {models.map(model => {
        const checked = model.id === selected.id;
        const description = model.id === "local" ? "即时规则 · 仅本机"
          : model.id === "deepseek_flash" ? (model.accepts_photo ? "快速分析 · 文字与照片" : "快速分析 · 文字")
          : model.id === "deepseek_pro" ? "深度推理 · 文字"
          : model.location === "cloud" ? "云端 · 文字" : "本机 · 文字";
        return <button key={model.id} role="menuitemradio" type="button" aria-checked={checked} tabIndex={checked ? 0 : -1}
          onClick={() => { close(); onSelect(model); }}><span><strong>{model.label}</strong><small>{description}</small></span>
          {checked && <span className="model-check" aria-hidden="true">✓</span>}</button>;
      })}
    </div>, document.body)}
  </>;
}
