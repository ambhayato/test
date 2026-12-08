const express = require('express');
const path = require('path');
const { load, save, cardKeyName } = require('./db');

const app = express();
const PORT = process.env.PORT || 4000;
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

app.use(express.json());
app.use(express.static(path.join(__dirname, 'public')));

function findCardKey(data, id) {
  return data.cardKeys.find((k) => k.id === id);
}

function findUser(data, code) {
  return data.users.find((u) => u.code === code);
}

function currentLoanFor(data, cardKeyId) {
  return data.loans.find((l) => l.cardKeyId === cardKeyId && !l.returnDate) || null;
}

function currentLoanForUser(data, userCode) {
  return data.loans.find((l) => !l.returnDate && l.userCode === userCode) || null;
}

function cardKeyWithStatus(data, cardKey) {
  const loan = currentLoanFor(data, cardKey.id);
  return {
    id: cardKey.id,
    name: cardKeyName(cardKey.id),
    status: loan ? '貸出中' : '在庫',
    currentLoan: loan,
  };
}

app.get('/api/card-keys', (req, res) => {
  const data = load();
  res.json(data.cardKeys.map((k) => cardKeyWithStatus(data, k)));
});

app.get('/api/card-keys/:id/history', (req, res) => {
  const id = Number(req.params.id);
  const data = load();
  const cardKey = findCardKey(data, id);
  if (!cardKey) return res.status(404).json({ error: 'カードキーが見つかりません' });

  const history = data.loans
    .filter((l) => l.cardKeyId === id)
    .sort((a, b) => b.useDate.localeCompare(a.useDate) || b.id - a.id);
  res.json(history);
});

app.post('/api/card-keys/:id/loans', (req, res) => {
  const id = Number(req.params.id);
  const { userCode, useDate, dueDate } = req.body || {};

  if (!userCode || !String(userCode).trim()) {
    return res.status(400).json({ error: '利用者を指定してください' });
  }
  if (!DATE_RE.test(useDate)) {
    return res.status(400).json({ error: '利用日の形式が正しくありません' });
  }
  if (!DATE_RE.test(dueDate)) {
    return res.status(400).json({ error: '返却予定日の形式が正しくありません' });
  }
  if (dueDate < useDate) {
    return res.status(400).json({ error: '返却予定日は利用日より後の日付にしてください' });
  }

  const data = load();
  const cardKey = findCardKey(data, id);
  if (!cardKey) return res.status(404).json({ error: 'カードキーが見つかりません' });
  if (currentLoanFor(data, id)) {
    return res.status(409).json({ error: 'このカードキーは現在貸出中です' });
  }

  const trimmedCode = String(userCode).trim();
  const user = findUser(data, trimmedCode);
  if (!user) {
    return res.status(400).json({ error: '指定した社員コードの利用者が見つかりません' });
  }

  const existingLoan = currentLoanForUser(data, trimmedCode);
  if (existingLoan) {
    return res.status(409).json({
      error: `${user.name}さんは既に${cardKeyName(existingLoan.cardKeyId)}を借りています`,
    });
  }

  const loan = {
    id: data.nextLoanId++,
    cardKeyId: id,
    userCode: user.code,
    user: user.name,
    useDate,
    dueDate,
    returnDate: null,
  };
  data.loans.push(loan);
  save(data);
  res.status(201).json(loan);
});

app.put('/api/loans/:id/return', (req, res) => {
  const id = Number(req.params.id);
  const { returnDate, requesterCode } = req.body || {};

  if (!DATE_RE.test(returnDate)) {
    return res.status(400).json({ error: '返却日の形式が正しくありません' });
  }

  const data = load();
  const loan = data.loans.find((l) => l.id === id);
  if (!loan) return res.status(404).json({ error: '貸出記録が見つかりません' });
  if (loan.returnDate) return res.status(409).json({ error: 'すでに返却済みです' });
  if (loan.userCode && loan.userCode !== requesterCode) {
    return res.status(403).json({ error: '本人以外は返却できません' });
  }
  if (returnDate < loan.useDate) {
    return res.status(400).json({ error: '返却日は利用日より後の日付にしてください' });
  }

  loan.returnDate = returnDate;
  save(data);
  res.json(loan);
});

app.get('/api/users', (req, res) => {
  const data = load();
  res.json(data.users);
});

app.post('/api/users', (req, res) => {
  const { code, name, department } = req.body || {};
  const trimmedCode = String(code || '').trim();
  const trimmedName = String(name || '').trim();
  const trimmedDepartment = String(department || '').trim();

  if (!trimmedCode) return res.status(400).json({ error: '社員コードを入力してください' });
  if (!trimmedName) return res.status(400).json({ error: '氏名を入力してください' });
  if (!trimmedDepartment) return res.status(400).json({ error: '所属部門を入力してください' });

  const data = load();
  if (data.users.some((u) => u.code === trimmedCode)) {
    return res.status(409).json({ error: 'この社員コードはすでに登録されています' });
  }

  const user = { code: trimmedCode, name: trimmedName, department: trimmedDepartment };
  data.users.push(user);
  save(data);
  res.status(201).json(user);
});

app.post('/api/users/import', (req, res) => {
  const { users } = req.body || {};
  if (!Array.isArray(users)) {
    return res.status(400).json({ error: '取込データの形式が正しくありません' });
  }

  const data = load();
  let added = 0;
  let updated = 0;
  const skipped = [];

  users.forEach((row, index) => {
    const code = String((row && row.code) || '').trim();
    const name = String((row && row.name) || '').trim();
    const department = String((row && row.department) || '').trim();

    if (!code || !name || !department) {
      skipped.push({ row: index + 1, reason: '社員コード・氏名・所属部門のいずれかが空です' });
      return;
    }

    const existing = data.users.find((u) => u.code === code);
    if (existing) {
      existing.name = name;
      existing.department = department;
      updated++;
    } else {
      data.users.push({ code, name, department });
      added++;
    }
  });

  save(data);
  res.json({ added, updated, skipped });
});

app.delete('/api/users/:code', (req, res) => {
  const code = req.params.code;
  const data = load();
  const index = data.users.findIndex((u) => u.code === code);
  if (index === -1) return res.status(404).json({ error: '利用者が見つかりません' });

  data.users.splice(index, 1);
  save(data);
  res.status(204).end();
});

app.listen(PORT, () => {
  console.log(`Card key management app listening on http://localhost:${PORT}`);
});
