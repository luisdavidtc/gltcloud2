// Redondear hacia arriba los días parciales hasta la hora de vencimiento.
document.querySelectorAll('.glt-summary [data-expiry]').forEach(label => {
    const days = Math.max(0, Math.ceil((Number(label.dataset.expiry) * 1000 - Date.now()) / 86400000));
    label.textContent = days === 1 ? 'En 1 día' : `En ${days} días`;
    label.classList.toggle('urgent', days <= 7);
});
