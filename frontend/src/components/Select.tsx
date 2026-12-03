import {
  Children,
  Fragment,
  isValidElement,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type SelectHTMLAttributes,
} from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, Search } from "lucide-react";

type Choice = { value: string; text: string; disabled: boolean };
function plainText(node: ReactNode): string {
  return Children.toArray(node)
    .map((child) =>
      isValidElement<{ children?: ReactNode }>(child)
        ? plainText(child.props.children)
        : String(child ?? ""),
    )
    .join("");
}
function choicesFrom(children: ReactNode): Choice[] {
  const choices: Choice[] = [];
  Children.forEach(children, (child) => {
    if (
      !isValidElement<{
        children?: ReactNode;
        value?: string | number;
        disabled?: boolean;
        label?: string;
      }>(child)
    )
      return;
    if (child.type === "option") {
      const text = child.props.label || plainText(child.props.children);
      choices.push({
        value: String(child.props.value ?? text),
        text,
        disabled: !!child.props.disabled,
      });
    } else if (child.type === Fragment || child.type === "optgroup")
      choices.push(
        ...choicesFrom(child.props.children).map((option) => ({
          ...option,
          disabled: option.disabled || !!child.props.disabled,
        })),
      );
  });
  return choices;
}

/** Keeps the native change/form contract; only the visible picker is custom. */
export function Select({
  children,
  className = "",
  value,
  defaultValue,
  disabled,
  id,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement>) {
  const options = choicesFrom(children);
  const [localValue, setLocalValue] = useState(
    String(
      defaultValue ?? options.find((option) => !option.disabled)?.value ?? "",
    ),
  );
  const selectedValue = String(value ?? localValue);
  const selected =
    options.find((option) => option.value === selectedValue) || options[0];
  const [open, setOpen] = useState(false);
  const [inheritedLabel, setInheritedLabel] = useState("");
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [position, setPosition] = useState({
    top: 0,
    left: 0,
    width: 0,
    maxHeight: 320,
  });
  const root = useRef<HTMLSpanElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const native = useRef<HTMLSelectElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const listId = useId();
  const filtered = options.filter(
    (option) =>
      !query.trim() ||
      option.text
        .toLocaleLowerCase()
        .includes(query.trim().toLocaleLowerCase()),
  );
  const searchable = options.length > 6;
  const label =
    props["aria-label"] || inheritedLabel || props.title || undefined;
  useLayoutEffect(() => {
    const owner = root.current?.closest("label");
    if (owner)
      setInheritedLabel(
        Array.from(owner.childNodes)
          .filter((node) => !node.contains(root.current))
          .map((node) => node.textContent || "")
          .join(" ")
          .trim(),
      );
  }, []);
  function close(restore = false) {
    setOpen(false);
    if (restore) trigger.current?.focus();
  }
  function reveal() {
    if (disabled) return;
    setQuery("");
    setActive(
      Math.max(
        0,
        options.findIndex(
          (option) => option.value === selectedValue && !option.disabled,
        ),
      ),
    );
    setOpen(true);
  }
  function choose(option: Choice) {
    if (option.disabled || !native.current) return;
    setLocalValue(option.value);
    native.current.value = option.value;
    native.current.dispatchEvent(new Event("change", { bubbles: true }));
    close(true);
  }
  function move(direction: number) {
    if (!filtered.some((option) => !option.disabled)) return;
    let next = active;
    for (let i = 0; i < filtered.length; i++) {
      next = (next + direction + filtered.length) % filtered.length;
      if (!filtered[next].disabled) {
        setActive(next);
        return;
      }
    }
  }
  function keys(event: React.KeyboardEvent) {
    if (event.key === "Escape" && open) {
      event.preventDefault();
      event.stopPropagation();
      close(true);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      open ? move(event.key === "ArrowDown" ? 1 : -1) : reveal();
    } else if (
      event.key === "Enter" ||
      (event.key === " " && event.target === trigger.current)
    ) {
      event.preventDefault();
      if (!open) reveal();
      else if (filtered[active]) choose(filtered[active]);
    } else if (event.key === "Home" && open) {
      event.preventDefault();
      setActive(filtered.findIndex((option) => !option.disabled));
    } else if (event.key === "End" && open) {
      event.preventDefault();
      setActive(
        filtered.length -
          1 -
          [...filtered].reverse().findIndex((option) => !option.disabled),
      );
    } else if (event.key === "Tab" && open) {
      if (event.target !== trigger.current) event.preventDefault();
      close(event.target !== trigger.current);
    }
  }
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const rect = trigger.current!.getBoundingClientRect();
      const width = Math.min(
        Math.max(rect.width, searchable ? 310 : 200),
        window.innerWidth - 24,
      );
      const desired = Math.min(
        360,
        filtered.length * 49 + (searchable ? 58 : 12),
      );
      const below = window.innerHeight - rect.bottom - 12;
      const above = rect.top - 12;
      const up = below < Math.min(230, desired) && above > below;
      const maxHeight = Math.max(90, Math.min(360, up ? above - 6 : below - 6));
      const height = Math.min(desired, maxHeight);
      setPosition({
        left: Math.max(12, Math.min(rect.left, window.innerWidth - width - 12)),
        top: up ? rect.top - height - 6 : rect.bottom + 6,
        width,
        maxHeight,
      });
    };
    place();
    window.addEventListener("resize", place);
    const scroll = (event: Event) => {
      if (!popup.current?.contains(event.target as Node)) place();
    };
    window.addEventListener("scroll", scroll, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", scroll, true);
    };
  }, [open, filtered.length, searchable]);
  useEffect(() => {
    if (!open) return;
    search.current?.focus();
    const outside = (event: PointerEvent) => {
      if (
        !root.current?.contains(event.target as Node) &&
        !popup.current?.contains(event.target as Node)
      )
        close();
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  useEffect(() => {
    popup.current
      ?.querySelector('[data-active="true"]')
      ?.scrollIntoView({ block: "nearest" });
  }, [active, open, query]);
  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);
  return (
    <span className={"select-control " + className} ref={root}>
      <select
        {...props}
        id={undefined}
        ref={native}
        value={value === undefined ? localValue : value}
        disabled={disabled}
        tabIndex={-1}
        aria-hidden="true"
        hidden
      >
        {children}
      </select>
      <button
        type="button"
        id={id}
        ref={trigger}
        className="select-trigger"
        role="combobox"
        aria-label={label}
        aria-labelledby={props["aria-labelledby"]}
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-controls={open ? listId : undefined}
        aria-activedescendant={
          open && filtered[active] ? `${listId}-${active}` : undefined
        }
        disabled={disabled}
        title={selected?.text}
        onClick={() => (open ? close() : reveal())}
        onKeyDown={keys}
      >
        <span
          className={
            "select-value " + (selected?.disabled ? "placeholder" : "")
          }
        >
          {selected?.text || "请选择"}
        </span>
        <ChevronDown
          size={15}
          className={open ? "select-chevron open" : "select-chevron"}
        />
      </button>
      {open &&
        createPortal(
          <div
            ref={popup}
            className="select-popup"
            style={{ ...position, maxHeight: position.maxHeight }}
            onKeyDown={keys}
          >
            {searchable && (
              <div className="select-search">
                <Search size={15} />
                <input
                  ref={search}
                  value={query}
                  onChange={(event) => {
                    setQuery(event.target.value);
                    setActive(0);
                  }}
                  placeholder="输入关键词查找…"
                  aria-label="搜索选项"
                  role="combobox"
                  aria-expanded="true"
                  aria-controls={listId}
                  aria-activedescendant={
                    filtered[active] ? `${listId}-${active}` : undefined
                  }
                />
              </div>
            )}
            <div
              id={listId}
              role="listbox"
              aria-label={label || "可选项"}
              className="select-options"
            >
              {filtered.length ? (
                filtered.map((option, index) => (
                  <div
                    key={`${option.value}-${index}`}
                    id={`${listId}-${index}`}
                    role="option"
                    aria-selected={option.value === selectedValue}
                    aria-disabled={option.disabled}
                    data-active={active === index}
                    className={
                      "select-option " +
                      (option.value === selectedValue ? "selected " : "") +
                      (option.disabled ? "disabled" : "")
                    }
                    onPointerMove={() => {
                      if (!option.disabled) setActive(index);
                    }}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => choose(option)}
                  >
                    <span>{option.text}</span>
                    {option.value === selectedValue && <Check size={15} />}
                  </div>
                ))
              ) : (
                <p className="select-no-results">没有匹配的选项</p>
              )}
            </div>
          </div>,
          document.body,
        )}
    </span>
  );
}
