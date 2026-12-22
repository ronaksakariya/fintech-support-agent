\dx
\dt
SELECT count(*) AS users FROM users;
SELECT status, debited, count(*) FROM transactions GROUP BY 1,2;
SELECT user_id, merchant, amount_minor, count(*), min(created_at), max(created_at)
FROM transactions GROUP BY 1,2,3 HAVING count(*) > 1;
SELECT status, count(*) FROM cards GROUP BY 1;
SELECT count(*) AS open_complaints FROM complaints WHERE status = 'open';
SELECT u.id AS user_without_transactions FROM users u
LEFT JOIN transactions t ON t.user_id = u.id WHERE t.id IS NULL;