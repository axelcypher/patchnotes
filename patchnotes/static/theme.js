// Runs before the first paint so the page never flashes in the other theme. Dark unless light was chosen.
try { if (localStorage.getItem('theme') === 'light') document.documentElement.classList.add('light'); } catch { /* no storage */ }
