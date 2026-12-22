() => {
  const CONTROLS =
    "button, select, [role=button], input:not([type=hidden], [type=checkbox], [type=radio], [type=range], [type=file], [type=image])";
  const TOOLBARS = "[role=toolbar], .toolbar, nav, header, footer, form, fieldset, menu";
  const REACHED = `${CONTROLS}, a[href], textarea, summary, input:not([type=hidden])`;
  const HEIGHT_TOLERANCE = 1;
  const WIDTH_TOLERANCE = 2;
  const SHARE = 0.3;
  const MOST_OVERLAPS = 50;

  const shown = (element) => {
    const box = element.getBoundingClientRect();
    return box.width > 1 && box.height > 1 && element.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  };

  const named = (element) => {
    if (element === document.body) {
      return "body";
    }
    const steps = [];
    for (let at = element; at && at !== document.body; at = at.parentElement) {
      if (at.id) {
        return [`#${CSS.escape(at.id)}`, ...steps].join(" > ");
      }
      const alike = at.parentElement ? [...at.parentElement.children].filter((other) => other.localName === at.localName) : [at];
      steps.unshift(alike.length > 1 ? `${at.localName}:nth-of-type(${alike.indexOf(at) + 1})` : at.localName);
    }
    return steps.join(" > ");
  };

  const inside = (inner, outer) =>
    inner.left >= outer.left && inner.right <= outer.right && inner.top >= outer.top && inner.bottom <= outer.bottom;

  const placedIn = (element, field) => {
    let at = element;
    while (at && !at.contains(field) && getComputedStyle(at).position !== "absolute") {
      at = at.parentElement;
    }
    return Boolean(at) && !at.contains(field) && inside(element.getBoundingClientRect(), field.getBoundingClientRect());
  };

  const isField = (element) => element.matches("input, select, textarea");

  const barOf = (control) => {
    let at = control.parentElement;
    while (at.matches("label, span")) {
      at = at.parentElement;
    }
    return control.closest(TOOLBARS) || at;
  };

  const rowsOf = (controls) => {
    const rows = [];
    for (const control of controls) {
      const box = control.getBoundingClientRect();
      const middle = (box.top + box.bottom) / 2;
      const row = rows.find((one) => {
        const center = (one.top + one.bottom) / 2;
        return (one.top < middle && middle < one.bottom) || (box.top < center && center < box.bottom);
      });
      if (row) {
        row.controls.push({ target: named(control), height: box.height });
        row.top = Math.min(row.top, box.top);
        row.bottom = Math.max(row.bottom, box.bottom);
      } else {
        rows.push({ top: box.top, bottom: box.bottom, controls: [{ target: named(control), height: box.height }] });
      }
    }
    return rows.filter((row) => row.controls.length > 1).map((row) => row.controls);
  };

  const toolbars = () => {
    const groups = new Map();
    for (const control of [...document.querySelectorAll(CONTROLS)].filter(shown)) {
      const bar = barOf(control);
      groups.set(bar, [...(groups.get(bar) || []), control]);
    }
    return [...groups].flatMap(([bar, controls]) =>
      rowsOf(controls.filter((control) => !controls.some((field) => isField(field) && placedIn(control, field)))).map((row) => {
        const heights = row.map((control) => control.height);
        const difference = Math.max(...heights) - Math.min(...heights);
        return { target: named(bar), controls: row, difference, uneven: difference > HEIGHT_TOLERANCE };
      })
    );
  };

  const clips = new Map();

  const clipOf = (element) => {
    if (!element || element === document.body || element === document.documentElement) {
      return { left: -Infinity, top: -Infinity, right: Infinity, bottom: Infinity };
    }
    if (!clips.has(element)) {
      const outer = clipOf(element.parentElement);
      const { overflowX, overflowY } = getComputedStyle(element);
      clips.set(element, overflowX === "visible" && overflowY === "visible" ? outer : common(outer, element.getBoundingClientRect()));
    }
    return clips.get(element);
  };

  const common = (first, second) => ({
    left: Math.max(first.left, second.left),
    top: Math.max(first.top, second.top),
    right: Math.min(first.right, second.right),
    bottom: Math.min(first.bottom, second.bottom),
  });

  const seenOf = (element) => {
    const clip = clipOf(element.matches(REACHED) ? element.parentElement : element);
    return boxesOf(element)
      .map((box) => common(clip, box))
      .filter((box) => box.right > box.left && box.bottom > box.top);
  };

  const boxesOf = (element) => {
    if (element.matches(REACHED)) {
      return [...element.getClientRects()];
    }
    return [...element.childNodes]
      .filter((node) => node.nodeType === Node.TEXT_NODE && node.textContent.trim())
      .flatMap((node) => {
        const range = document.createRange();
        range.selectNodeContents(node);
        return [...range.getClientRects()];
      });
  };

  const crossing = (first, second) => {
    const width = Math.min(first.right, second.right) - Math.max(first.left, second.left);
    const height = Math.min(first.bottom, second.bottom) - Math.max(first.top, second.top);
    return width > WIDTH_TOLERANCE && height > SHARE * Math.min(first.bottom - first.top, second.bottom - second.top);
  };

  const related = (first, second) =>
    first.contains(second) ||
    second.contains(first) ||
    (isField(first) && placedIn(second, first)) ||
    (isField(second) && placedIn(first, second));

  const overlaps = () => {
    const boxes = [...document.body.querySelectorAll("*")]
      .filter(shown)
      .flatMap((element) => seenOf(element).map((box) => ({ element, box })))
      .sort((first, second) => first.box.top - second.box.top);
    const found = new Map();
    boxes.forEach((one, index) => {
      for (let next = index + 1; next < boxes.length && boxes[next].box.top < one.box.bottom && found.size < MOST_OVERLAPS; next += 1) {
        const other = boxes[next];
        if (crossing(one.box, other.box) && !related(one.element, other.element)) {
          const pair = [named(one.element), named(other.element)].sort();
          found.set(pair.join("\n"), pair);
        }
      }
    });
    return [...found.values()];
  };

  return { toolbars: toolbars(), overlaps: overlaps() };
}
