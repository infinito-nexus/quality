() => {
  const CONTROLS =
    "button, select, [role=button], input:not([type=hidden], [type=checkbox], [type=radio], [type=range], [type=file], [type=image])";
  const TOOLBARS = "[role=toolbar], .toolbar, nav, header, footer, form, fieldset, menu";
  const REACHED = `${CONTROLS}, a[href], textarea, summary, input:not([type=hidden])`;
  const HEIGHT_TOLERANCE = 1;
  const WIDTH_TOLERANCE = 2;
  const SHARE = 0.3;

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

  const rowsOf = (controls) => {
    const rows = [];
    for (const control of controls) {
      const box = control.getBoundingClientRect();
      const middle = (box.top + box.bottom) / 2;
      const row = rows.find((one) => one.top < middle && middle < one.bottom);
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
      const bar = control.closest(TOOLBARS) || control.parentElement;
      groups.set(bar, [...(groups.get(bar) || []), control]);
    }
    return [...groups].flatMap(([bar, controls]) =>
      rowsOf(controls).map((row) => {
        const heights = row.map((control) => control.height);
        const difference = Math.max(...heights) - Math.min(...heights);
        return { target: named(bar), controls: row, difference, uneven: difference > HEIGHT_TOLERANCE };
      })
    );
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
    return width > WIDTH_TOLERANCE && height > SHARE * Math.min(first.height, second.height);
  };

  const overlaps = () => {
    const boxes = [...document.body.querySelectorAll("*")]
      .filter(shown)
      .flatMap((element) => boxesOf(element).map((box) => ({ element, box })))
      .sort((first, second) => first.box.top - second.box.top);
    const found = new Map();
    boxes.forEach((one, index) => {
      for (const other of boxes.slice(index + 1)) {
        if (other.box.top >= one.box.bottom) {
          break;
        }
        const nested = one.element.contains(other.element) || other.element.contains(one.element);
        if (!nested && crossing(one.box, other.box)) {
          const pair = [named(one.element), named(other.element)].sort();
          found.set(pair.join("\n"), pair);
        }
      }
    });
    return [...found.values()];
  };

  return { toolbars: toolbars(), overlaps: overlaps() };
}
