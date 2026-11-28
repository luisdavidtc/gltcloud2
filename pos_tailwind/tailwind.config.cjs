module.exports = {
  content: ["./templates/sales/sale_form.html"],
  prefix: "tw-",
  corePlugins: { preflight: false },
  theme: { extend: { gridTemplateColumns: { pos: "minmax(0,1fr) minmax(260px,32%)" } } },
};
