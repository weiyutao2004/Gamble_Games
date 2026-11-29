/* Plain strings and tagged templates share the English message catalog. */
function tr(message, ...values) {
    const key = typeof message === "string" ? message :
        message.map((part, i) => part + (i < values.length ? "{" + i + "}" : "")).join("");
    const translated = globalThis.englishMessages ?? {};
    return (Object.hasOwn(translated, key) ? translated[key] : key)
        .replace(/\{(\d+)\}/g, (placeholder, index) => index < values.length ? String(values[index]) : placeholder);
}
