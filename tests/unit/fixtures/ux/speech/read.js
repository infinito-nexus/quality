export function report(done, name) {
  const label = "not an error";
  if (!done) {
    console.error(
      `cannot read ${name};`,
      "check the path"
    );
  }
  return label;
}
