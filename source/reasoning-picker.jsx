import React, { useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const levels = [
  { id: "none", label: "极速", description: "仅本地规则" },
  { id: "low", label: "标准", description: "快速分析" },
  { id: "medium", label: "均衡", description: "默认" },
  { id: "high", label: "深度", description: "开启深度思考" },
  { id: "max", label: "极限", description: "最高思考等级" },
];

export function ReasoningPicker({ value, onChange, disabled }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [highlight, setHighlight] = useState(0);
  const trigger = useRef(null);
  const panel = useRef(null);
  const search = useRef(null);
  const menuId = useId();
  const listId = menuId + "-list";
  const selected = levels.find(level => level.id === value) || levels[2];
  const matching = levels.filter(level =>
    (level.id + " " + level.label + " " + level.description).includes(query.trim().toLowerCase())
  );
  const active = matching[highlight];
  const optionId = level => listId + "-" + level.id;

  useLayoutEffect(() => {
    if (disabled) { setOpen(false); return; }
    if (!open) return;
    const place = () => {
      const anchor = trigger.current.getBoundingClientRect();
      const width = Math.min(264, window.innerWidth - 24);
      Object.assign(panel.current.style, {
        width: width + "px",
        left: Math.min(Math.max(12, anchor.right - width), window.innerWidth - width - 12) + "px",
        bottom: window.innerHeight - anchor.top + 8 + "px",
        maxHeight: Math.max(0, anchor.top - 20) + "px",
      });
    };
    const closeOutside = event => {
      if (!trigger.current.contains(event.target) && !panel.current.contains(event.target)) setOpen(false);
    };
    place();
    search.current.focus({ preventScroll: true });
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("focusin", closeOutside);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("focusin", closeOutside);
    };
  }, [open, disabled]);

  useLayoutEffect(() => {
    if (open && active) document.getElementById(optionId(active))?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  function close() {
    setOpen(false);
    trigger.current.focus({ preventScroll: true });
  }

  function select(level) {
    onChange(level.id);
    close();
  }

  function handleKey(event) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Escape") {
      event.preventDefault();
      close();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (matching.length) {
        const offset = event.key === "ArrowDown" ? 1 : -1;
        setHighlight(index => (index + offset + matching.length) % matching.length);
      }
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (active) select(active);
    }
  }

  return <>
    <button ref={trigger} type="button" className="reasoning-trigger" disabled={disabled}
      aria-label={"思考等级：" + selected.label} aria-haspopup="dialog" aria-expanded={open && !disabled}
      aria-controls={open && !disabled ? menuId : undefined}
      onClick={() => {
        if (open) close();
        else {
          setQuery("");
          setHighlight(levels.indexOf(selected));
          setOpen(true);
        }
      }}>
      <span aria-hidden="true">⚡</span>{selected.label}
    </button>
    {open && !disabled && createPortal(
      <div ref={panel} id={menuId} className="reasoning-menu" role="dialog" aria-label="思考等级">
        <input ref={search} value={query} type="text" placeholder="搜索思考等级…"
          role="combobox" aria-label="搜索思考等级" aria-autocomplete="list"
          aria-controls={listId} aria-expanded="true" aria-activedescendant={active ? optionId(active) : undefined}
          onKeyDown={handleKey} onChange={event => { setQuery(event.target.value); setHighlight(0); }} />
        <ul id={listId} role="listbox" aria-label="等级选项">
          {matching.map((level, index) => <li key={level.id} id={optionId(level)} role="option"
            aria-selected={level.id === value} data-highlight={index === highlight}
            onMouseDown={event => event.preventDefault()} onClick={() => select(level)}>
            <strong>{level.label}</strong><span>{level.id} · {level.description}</span>
            {level.id === value && <span className="reasoning-check" aria-hidden="true">✓</span>}
          </li>)}
        </ul>
        {!matching.length && <p className="reasoning-empty" role="status">没有匹配的等级</p>}
      </div>, document.body
    )}
  </>;
}
