/**
 * Auth JS — handles login & registration forms.
 * Calls the Flask API, stores tokens in sessionStorage,
 * and sets the Flask session via a redirect.
 */

const API = '/api/auth';

// ── Login ──────────────────────────────────────────────
const loginForm = document.getElementById('login-form');
if (loginForm) {
    loginForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const btn = document.getElementById('login-btn');
        const btnText = document.getElementById('login-btn-text');
        const spinner = document.getElementById('login-btn-spinner');
        const errorDiv = document.getElementById('login-error');
        const errorText = document.getElementById('login-error-text');

        // UI: loading state
        btn.disabled = true;
        btnText.textContent = 'Signing in...';
        spinner.classList.remove('d-none');
        errorDiv.classList.add('d-none');

        const payload = {
            email: document.getElementById('email').value.trim(),
            password: document.getElementById('password').value,
        };

        try {
            const resp = await fetch(`${API}/login`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await resp.json();

            if (resp.ok && data.success) {
                // Store tokens
                sessionStorage.setItem('access_token', data.data.access_token);
                sessionStorage.setItem('refresh_token', data.data.refresh_token);
                sessionStorage.setItem('user', JSON.stringify(data.data.user));

                // Set Flask session via a POST to our session endpoint
                await fetch('/api/session/set', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'Authorization': `Bearer ${data.data.access_token}`,
                    },
                    body: JSON.stringify({
                        access_token: data.data.access_token,
                    }),
                });

                window.location.href = '/dashboard';
            } else {
                errorText.textContent = data.message || 'Login failed.';
                errorDiv.classList.remove('d-none');
            }
        } catch (err) {
            errorText.textContent = 'Network error. Please try again.';
            errorDiv.classList.remove('d-none');
        } finally {
            btn.disabled = false;
            btnText.textContent = 'Sign In';
            spinner.classList.add('d-none');
        }
    });
}

// ── Register ───────────────────────────────────────────
const registerForm = document.getElementById('register-form');
if (registerForm) {
    registerForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const btn = document.getElementById('register-btn');
        const btnText = document.getElementById('register-btn-text');
        const spinner = document.getElementById('register-btn-spinner');
        const errorDiv = document.getElementById('register-error');
        const errorText = document.getElementById('register-error-text');

        btn.disabled = true;
        btnText.textContent = 'Creating account...';
        spinner.classList.remove('d-none');
        errorDiv.classList.add('d-none');

        const payload = {
            name: document.getElementById('name').value.trim(),
            email: document.getElementById('email').value.trim(),
            password: document.getElementById('password').value,
        };

        const phone = document.getElementById('phone').value.trim();
        if (phone) payload.phone = phone;

        try {
            const resp = await fetch(`${API}/register`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await resp.json();

            if (resp.ok && data.success) {
                sessionStorage.setItem('access_token', data.data.access_token);
                sessionStorage.setItem('refresh_token', data.data.refresh_token);
                sessionStorage.setItem('user', JSON.stringify(data.data.user));

                await fetch('/api/session/set', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'Authorization': `Bearer ${data.data.access_token}`,
                    },
                    body: JSON.stringify({
                        access_token: data.data.access_token,
                    }),
                });

                window.location.href = '/dashboard';
            } else {
                const msg = data.details ? data.details.join('<br>') : (data.message || 'Registration failed.');
                errorText.innerHTML = msg;
                errorDiv.classList.remove('d-none');
            }
        } catch (err) {
            errorText.textContent = 'Network error. Please try again.';
            errorDiv.classList.remove('d-none');
        } finally {
            btn.disabled = false;
            btnText.textContent = 'Create Account';
            spinner.classList.add('d-none');
        }
    });
}
