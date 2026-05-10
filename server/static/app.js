const form = document.getElementById('form');
const input = document.getElementById('input');
const log = document.getElementById('log');

function append(role, text) {
    const div = document.createElement('div');
    div.className = `msg ${role}`;
    div.textContent = text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
}

async function send(text) {
    append('user', text);
    try {
        const res = await fetch('/command', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text }),
        });
        const data = await res.json();
        append(data.ok ? 'bot ok' : 'bot err', data.message);
    } catch (err) {
        append('bot err', `Network error: ${err.message}`);
    }
}

form.addEventListener('submit', (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = '';
    send(text);
});
