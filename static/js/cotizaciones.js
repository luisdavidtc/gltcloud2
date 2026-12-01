(() => {
  'use strict';
  const form = document.getElementById('cotizacionForm');
  if (!form) return;
  const body = document.getElementById('lineasBody');
  const count = document.getElementById('id_lineas-TOTAL_FORMS');
  const search = document.getElementById('buscarProducto');
  const results = document.getElementById('resultadosProductos');
  const catalog = new Map();
  let timer, controller;
  const money = n => new Intl.NumberFormat('es-CO', {style:'currency',currency:'COP',maximumFractionDigits:2}).format(n);
  function recalc() {
    let subtotal=0, iva=0, unknown=false;
    for (const row of body.querySelectorAll('.cot-linea')) {
      if (row.querySelector('[name$="-DELETE"]').checked) continue;
      const id=row.querySelector('[name$="-producto"]').value;
      const qty=Number(row.querySelector('[name$="-cantidad"]').value || 0);
      const price=Number(row.querySelector('[name$="-precio_unitario"]').value || 0);
      const value=qty*price;
      row.querySelector('.importe').textContent=money(value);
      if (!id) continue;
      subtotal += value;
      if (catalog.has(id)) iva += value-value/(1+Number(catalog.get(id).iva)/100);
      else unknown=true;
    }
    const pct=Math.max(0,Math.min(100,Number(document.getElementById('id_descuento_porcentaje').value || 0)));
    document.getElementById('cotSubtotal').textContent=money(subtotal);
    document.getElementById('cotDescuento').textContent=money(subtotal*pct/100);
    document.getElementById('cotTotal').textContent=money(subtotal*(1-pct/100));
    document.getElementById('cotIva').textContent=unknown ? 'Se confirma al guardar' : money(iva*(1-pct/100));
  }
  function addRow(product) {
    const index=Number(count.value);
    if (index>=100) { window.erpToast('Puedes agregar hasta 100 líneas.', 'warning'); return; }
    const markup=document.getElementById('lineaVacia').innerHTML.replaceAll('__prefix__',String(index));
    const template=document.createElement('template'); template.innerHTML=markup;
    const row=template.content.querySelector('tr'); body.append(row); count.value=index+1;
    row.querySelector('[name$="-cantidad"]').value=1;
    if (product) {
      const select=row.querySelector('[name$="-producto"]');
      if (![...select.options].some(o=>o.value===String(product.id))) select.add(new Option(product.nombre,product.id));
      select.value=String(product.id);
      row.querySelector('[name$="-precio_unitario"]').value=product.precio;
    }
    recalc();
  }
  document.getElementById('agregarLinea').addEventListener('click',()=>addRow());
  body.addEventListener('change',event=>{
    if (event.target.name.endsWith('-producto')) {
      const p=catalog.get(event.target.value);
      if (p) event.target.closest('tr').querySelector('[name$="-precio_unitario"]').value=p.precio;
    }
    recalc();
  });
  form.addEventListener('input',recalc);
  search.addEventListener('input',()=>{
    clearTimeout(timer); if(controller)controller.abort();
    const q=search.value.trim(); results.replaceChildren(); if(!q)return;
    timer=setTimeout(async()=>{
      controller=new AbortController();
      try {
        const response=await fetch(form.dataset.productosUrl+'?q='+encodeURIComponent(q),{signal:controller.signal});
        if(!response.ok)throw new Error('No se pudo buscar productos.');
        const data=await response.json(); results.replaceChildren();
        for(const p of data.resultados){
          catalog.set(String(p.id),p);
          const button=document.createElement('button');button.type='button';button.className='list-group-item list-group-item-action';
          button.textContent=p.nombre+' · '+money(Number(p.precio));
          button.addEventListener('click',()=>{addRow(p);results.replaceChildren();search.value='';search.focus();});
          results.append(button);
        }
        recalc();
      }catch(error){if(error.name!=='AbortError')results.textContent=error.message;}
    },250);
  });
  recalc();
})();
