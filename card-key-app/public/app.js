const navItems = document.querySelectorAll('.nav-item');
const views = document.querySelectorAll('.view');
const cardKeyGrid = document.getElementById('card-key-grid');
const loanForm = document.getElementById('loan-form');
const loanLoginNotice = document.getElementById('loan-login-notice');
const loanCardKeySelect = document.getElementById('loan-card-key');
const loanProxyCheckbox = document.getElementById('loan-proxy-checkbox');
const loanUserFixed = document.getElementById('loan-user-fixed');
const loanUserSelect = document.getElementById('loan-user-select');
const loanUseDateInput = document.getElementById('loan-use-date');
const loanDueDateInput = document.getElementById('loan-due-date');
const loanMessage = document.getElementById('loan-message');
const dashboardMessage = document.getElementById('dashboard-message');
const historyCardKeySelect = document.getElementById('history-card-key');
const historyBody = document.getElementById('history-body');
const userForm = document.getElementById('user-form');
const userCodeInput = document.getElementById('user-code-input');
const userNameInput = document.getElementById('user-name-input');
const userDepartmentInput = document.getElementById('user-department-input');
const userMessage = document.getElementById('user-message');
const userListEl = document.getElementById('user-list');
const loginStatusEl = document.getElementById('login-status');
const exportUsersBtn = document.getElementById('export-users-btn');
const importUsersBtn = document.getElementById('import-users-btn');
const importUsersFile = document.getElementById('import-users-file');
const importMessage = document.getElementById('import-message');

const USER_EXPORT_HEADERS = ['社員コード', '氏名', '所属部門'];

const LOGIN_STORAGE_KEY = 'cardKeyApp.loggedInCode';
let currentUser = null;
let allUsers = [];

function todayStr() {
  return new Date().toISOString().slice(0, 10);
}

async function api(path, options) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (res.status === 204) return null;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(body.error || 'エラーが発生しました');
  }
  return body;
}

function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

function switchView(viewName) {
  views.forEach((v) => v.classList.toggle('active', v.id === `view-${viewName}`));
  navItems.forEach((item) => item.classList.toggle('active', item.dataset.view === viewName));
}

let dashboardMessageTimer = null;
function showDashboardMessage(text) {
  dashboardMessage.textContent = text;
  clearTimeout(dashboardMessageTimer);
  dashboardMessageTimer = setTimeout(() => {
    dashboardMessage.textContent = '';
  }, 5000);
}

function goToLoanForm(cardKeyId) {
  switchView('loan');
  loanCardKeySelect.value = String(cardKeyId);
}

navItems.forEach((item) => {
  item.addEventListener('click', () => {
    clearTimeout(dashboardMessageTimer);
    dashboardMessage.textContent = '';
    switchView(item.dataset.view);
  });
});

// ---- Login (required only for registering/returning a loan) ----

function renderLoginStatus() {
  if (currentUser) {
    loginStatusEl.innerHTML = `
      <span>ログイン中: <strong>${escapeHtml(currentUser.code)} ${escapeHtml(currentUser.name)}</strong></span>
      <button id="logout-btn" class="ghost">ログアウト</button>
    `;
    document.getElementById('logout-btn').addEventListener('click', logout);
  } else {
    loginStatusEl.innerHTML = `
      <form id="header-login-form" class="header-login-form">
        <input id="header-login-code" type="text" placeholder="社員コード" autocomplete="off" />
        <button type="submit">ログイン</button>
      </form>
      <span id="header-login-message" class="message error"></span>
    `;
    document.getElementById('header-login-form').addEventListener('submit', handleLoginSubmit);
  }
}

async function handleLoginSubmit(e) {
  e.preventDefault();
  const codeInput = document.getElementById('header-login-code');
  const messageEl = document.getElementById('header-login-message');
  const code = codeInput.value.trim();
  if (!code) return;

  const user = allUsers.find((u) => u.code === code);
  if (!user) {
    messageEl.textContent = '登録されていない社員コードです';
    return;
  }

  currentUser = user;
  localStorage.setItem(LOGIN_STORAGE_KEY, code);
  renderLoginStatus();
  updateLoanViewAccess();
  await loadCardKeys();
  await loadHistory();
}

function logout() {
  currentUser = null;
  localStorage.removeItem(LOGIN_STORAGE_KEY);
  renderLoginStatus();
  updateLoanViewAccess();
  loadCardKeys();
  loadHistory();
}

function restoreLoginFromStorage() {
  const savedCode = localStorage.getItem(LOGIN_STORAGE_KEY);
  if (!savedCode) return;
  const user = allUsers.find((u) => u.code === savedCode);
  if (user) {
    currentUser = user;
  } else {
    localStorage.removeItem(LOGIN_STORAGE_KEY);
  }
}

function updateLoanViewAccess() {
  if (currentUser) {
    loanLoginNotice.style.display = 'none';
    loanForm.style.display = '';
    updateLoanUserFieldVisibility();
  } else {
    loanLoginNotice.style.display = '';
    loanForm.style.display = 'none';
  }
}

// ---- Dashboard ----

function renderCardKeys(cardKeys) {
  cardKeyGrid.innerHTML = '';
  cardKeys.forEach((k) => {
    const isAvailable = k.status === '在庫';
    const div = document.createElement('div');
    div.className = `card ${isAvailable ? 'status-available' : 'status-loaned'}`;

    const line1 = k.currentLoan ? `利用者　　: ${escapeHtml(k.currentLoan.user)}` : '';
    const line2 = k.currentLoan ? `利用日　　: ${k.currentLoan.useDate}` : '';
    const line3 = k.currentLoan ? `返却予定日: ${k.currentLoan.dueDate}` : '';

    div.innerHTML = `
      <div class="card-visual">
        <div class="card-visual-top">
          <span class="card-chip"></span>
          <span class="card-visual-badge">${isAvailable ? '在庫' : '貸出中'}</span>
        </div>
        <div class="card-visual-bottom">
          <span class="card-visual-name">${escapeHtml(k.name)}</span>
          <span class="card-visual-brand">SI SECURITY CARD</span>
        </div>
      </div>
      <div class="card-detail">
        <div>${line1 || '&nbsp;'}</div>
        <div>${line2 || '&nbsp;'}</div>
        <div>${line3 || '&nbsp;'}</div>
      </div>
      <div class="card-action"></div>
    `;

    const actionEl = div.querySelector('.card-action');
    const btn = document.createElement('button');
    if (k.currentLoan) {
      btn.className = 'secondary';
      btn.textContent = '返却する';
      const isOwner = currentUser && (!k.currentLoan.userCode || k.currentLoan.userCode === currentUser.code);
      if (isOwner) {
        btn.addEventListener('click', () => returnLoan(k.currentLoan.id));
      } else {
        btn.disabled = true;
        btn.title = currentUser ? '本人のみ返却できます' : 'ログインしてください';
      }
    } else {
      btn.textContent = '貸出登録へ';
      btn.addEventListener('click', () => goToLoanForm(k.id));
    }
    actionEl.appendChild(btn);

    cardKeyGrid.appendChild(div);
  });
}

async function loadCardKeys() {
  const cardKeys = await api('/api/card-keys');
  renderCardKeys(cardKeys);
  return cardKeys;
}

// ---- Loan form ----

function populateLoanUserSelect() {
  loanUserSelect.innerHTML = allUsers
    .map((u) => `<option value="${escapeHtml(u.code)}">${escapeHtml(u.name)}(${escapeHtml(u.code)})</option>`)
    .join('');
}

function updateLoanUserFieldVisibility() {
  if (!currentUser) return;
  if (loanProxyCheckbox.checked) {
    loanUserFixed.style.display = 'none';
    loanUserSelect.style.display = '';
  } else {
    loanUserFixed.style.display = '';
    loanUserSelect.style.display = 'none';
    loanUserFixed.value = `${currentUser.name}(${currentUser.code})`;
  }
}

loanProxyCheckbox.addEventListener('change', updateLoanUserFieldVisibility);

async function populateCardKeySelects() {
  const cardKeys = await api('/api/card-keys');

  const currentLoanSelection = loanCardKeySelect.value;
  loanCardKeySelect.innerHTML = cardKeys
    .filter((k) => k.status === '在庫')
    .map((k) => `<option value="${k.id}">${escapeHtml(k.name)}</option>`)
    .join('') || '<option value="">貸出可能なカードキーがありません</option>';
  if (Array.from(loanCardKeySelect.options).some((o) => o.value === currentLoanSelection)) {
    loanCardKeySelect.value = currentLoanSelection;
  }

  const currentHistorySelection = historyCardKeySelect.value;
  historyCardKeySelect.innerHTML = cardKeys
    .map((k) => `<option value="${k.id}">${escapeHtml(k.name)}</option>`)
    .join('');
  if (Array.from(historyCardKeySelect.options).some((o) => o.value === currentHistorySelection)) {
    historyCardKeySelect.value = currentHistorySelection;
  }
}

// ---- History ----

async function loadHistory() {
  const id = historyCardKeySelect.value;
  if (!id) {
    historyBody.innerHTML = '';
    return;
  }
  const history = await api(`/api/card-keys/${id}/history`);
  historyBody.innerHTML = '';

  if (history.length === 0) {
    historyBody.innerHTML = '<tr><td colspan="6">利用履歴はありません</td></tr>';
    return;
  }

  history.forEach((loan) => {
    const tr = document.createElement('tr');
    const status = loan.returnDate ? '返却済み' : '貸出中';
    tr.innerHTML = `
      <td>${escapeHtml(loan.user)}</td>
      <td>${loan.useDate}</td>
      <td>${loan.dueDate}</td>
      <td>${loan.returnDate || '-'}</td>
      <td>${status}</td>
      <td></td>
    `;
    if (!loan.returnDate) {
      const isOwner = currentUser && (!loan.userCode || loan.userCode === currentUser.code);
      const btn = document.createElement('button');
      btn.textContent = '返却する';
      if (isOwner) {
        btn.addEventListener('click', () => returnLoan(loan.id));
      } else {
        btn.disabled = true;
        btn.title = currentUser ? '本人のみ返却できます' : 'ログインしてください';
      }
      tr.lastElementChild.appendChild(btn);
    }
    historyBody.appendChild(tr);
  });
}

async function returnLoan(loanId) {
  if (!currentUser) return;
  if (!confirm('返却しますか？')) return;
  try {
    await api(`/api/loans/${loanId}/return`, {
      method: 'PUT',
      body: JSON.stringify({ returnDate: todayStr(), requesterCode: currentUser.code }),
    });
    await refreshAll();
    switchView('dashboard');
  } catch (err) {
    alert(err.message);
  }
}

// ---- User master ----

async function loadUsers() {
  allUsers = await api('/api/users');
  populateLoanUserSelect();
  restoreLoginFromStorage();

  userListEl.innerHTML = '';
  if (allUsers.length === 0) {
    userListEl.innerHTML = '<tr><td colspan="4" class="user-list-empty">登録されている利用者はいません</td></tr>';
    return;
  }
  allUsers.forEach((u) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td>${escapeHtml(u.code)}</td>
      <td>${escapeHtml(u.name)}</td>
      <td>${escapeHtml(u.department)}</td>
      <td></td>
    `;
    const btn = document.createElement('button');
    btn.className = 'secondary';
    btn.textContent = '削除';
    btn.addEventListener('click', () => deleteUser(u.code));
    tr.lastElementChild.appendChild(btn);
    userListEl.appendChild(tr);
  });
}

async function deleteUser(code) {
  try {
    await api(`/api/users/${encodeURIComponent(code)}`, { method: 'DELETE' });
    if (currentUser && currentUser.code === code) {
      logout();
    }
    await loadUsers();
  } catch (err) {
    alert(err.message);
  }
}

function exportUsersToExcel() {
  const rows = [USER_EXPORT_HEADERS, ...allUsers.map((u) => [u.code, u.name, u.department])];
  const worksheet = XLSX.utils.aoa_to_sheet(rows);
  const workbook = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(workbook, worksheet, '利用者マスタ');
  XLSX.writeFile(workbook, 'card-key-users.xlsx');
}

async function importUsersFromExcel(file) {
  importMessage.textContent = '';
  importMessage.className = 'message';

  try {
    const buffer = await file.arrayBuffer();
    const workbook = XLSX.read(buffer, { type: 'array' });
    const sheet = workbook.Sheets[workbook.SheetNames[0]];
    const rows = XLSX.utils.sheet_to_json(sheet, { defval: '' });

    const users = rows.map((row) => ({
      code: String(row['社員コード'] ?? '').trim(),
      name: String(row['氏名'] ?? '').trim(),
      department: String(row['所属部門'] ?? '').trim(),
    }));

    const result = await api('/api/users/import', {
      method: 'POST',
      body: JSON.stringify({ users }),
    });

    let text = `取込完了: 追加${result.added}件 / 更新${result.updated}件`;
    if (result.skipped.length > 0) {
      text += ` / スキップ${result.skipped.length}件`;
    }
    importMessage.textContent = text;
    importMessage.classList.add(result.skipped.length > 0 ? 'error' : 'success');
    await loadUsers();
  } catch (err) {
    importMessage.textContent = '取込に失敗しました: ' + err.message;
    importMessage.classList.add('error');
  }
}

exportUsersBtn.addEventListener('click', exportUsersToExcel);
importUsersBtn.addEventListener('click', () => importUsersFile.click());
importUsersFile.addEventListener('change', () => {
  const file = importUsersFile.files[0];
  importUsersFile.value = '';
  if (file) importUsersFromExcel(file);
});

async function refreshAll() {
  await loadUsers();
  renderLoginStatus();
  updateLoanViewAccess();
  await loadCardKeys();
  await populateCardKeySelects();
  await loadHistory();
}

historyCardKeySelect.addEventListener('change', loadHistory);

loanForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  loanMessage.textContent = '';
  loanMessage.className = 'message';

  if (!currentUser) return;

  const cardKeyId = loanCardKeySelect.value;
  if (!cardKeyId) {
    loanMessage.textContent = '貸出可能なカードキーがありません';
    loanMessage.classList.add('error');
    return;
  }

  const userCode = loanProxyCheckbox.checked ? loanUserSelect.value : currentUser.code;
  if (!userCode) {
    loanMessage.textContent = '代理登録する利用者を選択してください';
    loanMessage.classList.add('error');
    return;
  }

  try {
    await api(`/api/card-keys/${cardKeyId}/loans`, {
      method: 'POST',
      body: JSON.stringify({
        userCode,
        useDate: loanUseDateInput.value,
        dueDate: loanDueDateInput.value,
      }),
    });
    loanForm.reset();
    loanProxyCheckbox.checked = false;
    loanUseDateInput.value = todayStr();
    await refreshAll();
    switchView('dashboard');
    showDashboardMessage('貸出登録しました');
  } catch (err) {
    loanMessage.textContent = err.message;
    loanMessage.classList.add('error');
  }
});

userForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  userMessage.textContent = '';
  userMessage.className = 'message';

  try {
    await api('/api/users', {
      method: 'POST',
      body: JSON.stringify({
        code: userCodeInput.value,
        name: userNameInput.value,
        department: userDepartmentInput.value,
      }),
    });
    userForm.reset();
    await loadUsers();
  } catch (err) {
    userMessage.textContent = err.message;
    userMessage.classList.add('error');
  }
});

loanUseDateInput.value = todayStr();
switchView('dashboard');
refreshAll();
