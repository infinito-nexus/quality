from tests.integration.support import findings_of_rule

RULE = "clean.inline-sql"
FIXTURES = {
    "lib.rs": (
        "async fn hits(pool: &PgPool, conn: &mut PgConnection) {\n"
        '    sqlx::query("INSERT INTO orders (id) VALUES ($1)").bind(1).execute(pool).await;\n'
        '    sqlx::query_as::<_, Order>("select * from orders").fetch_all(pool).await;\n'
        '    let row = sqlx::query!("SELECT id FROM orders WHERE id = $1", 1).fetch_one(pool).await;\n'
        '    let typed = sqlx::query_as!(Order, r#"\n'
        "        -- newest first\n"
        '        SELECT id FROM orders ORDER BY id DESC"#).fetch_all(pool).await;\n'
        '    conn.execute("DELETE FROM orders").await;\n'
        '    client.query("UPDATE orders SET paid = true", &[]).await;\n'
        "}\n"
        "async fn clean(pool: &PgPool) {\n"
        '    sqlx::query_file!("queries/insert_order.sql", 1).execute(pool).await;\n'
        '    sqlx::query(include_str!("insert_order.sql")).execute(pool).await;\n'
        '    log::info!("select a file");\n'
        '    let builder = QueryBuilder::new("orders");\n'
        "    sqlx::query(&statement).execute(pool).await;\n"
        "}\n"
    ),
    "app.py": (
        "from sqlalchemy import text\n"
        "\n"
        'cursor.execute("INSERT INTO orders (id) VALUES (%s)", (1,))\n'
        "cursor.executemany('''\n"
        "    -- bulk\n"
        "    insert into orders (id) values (%s)''', rows)\n"
        'session.execute(text("SELECT id FROM orders"))\n'
        'Order.objects.raw(f"SELECT * FROM orders WHERE id = {order_id}")\n'
        'cursor.execute("SELECT id " "FROM orders")\n'
        "\n"
        'cursor.execute(Path("queries/insert_order.sql").read_text())\n'
        'logger.info("select a file")\n'
        "session.execute(select(Order))\n"
        "cursor.execute(statement)\n"
    ),
    "db.js": (
        'await pool.query("SELECT id FROM orders WHERE id = $1", [1]);\n'
        "await knex.raw(`\n"
        "  update orders set paid = true`);\n"
        "db.prepare('DELETE FROM orders WHERE id = ?').run(1);\n"
        'await client.query("SELECT id FROM orders " + where);\n'
        "\n"
        'await pool.query(readFileSync("queries/select.sql", "utf8"));\n'
        'console.log("select a file");\n'
        'await knex("orders").select("id");\n'
        'const found = pattern.exec("plain text");\n'
    ),
    "db.ts": "await pool.query(`SELECT id FROM orders`);\nawait pool.query(sqlText);\n",
    "view.tsx": 'export const A = () => <b>{db.prepare("select 1").get()}</b>;\n',
    "db.go": (
        "package db\n"
        "\n"
        "func hits(ctx context.Context, db *sql.DB) {\n"
        '\tdb.Query("SELECT id FROM orders")\n'
        "\tdb.QueryRowContext(ctx, `\n"
        "\t\tselect id from orders where id = $1`, 1)\n"
        '\tdb.ExecContext(ctx, "DELETE FROM orders")\n'
        "}\n"
        "\n"
        "func clean(ctx context.Context, db *sql.DB) {\n"
        "\tdb.QueryContext(ctx, queries.SelectOrders)\n"
        '\tlog.Printf("select a file")\n'
        "}\n"
    ),
    "Orders.java": (
        "interface OrderRepository extends JpaRepository<Order, Long> {\n"
        '    @Query("SELECT o FROM Order o WHERE o.paid = false")\n'
        "    List<Order> unpaid();\n"
        "\n"
        '    @Query(value = "select * from orders", nativeQuery = true)\n'
        "    List<Order> all();\n"
        "\n"
        '    @Query(name = "Order.unpaid")\n'
        "    List<Order> named();\n"
        "}\n"
        "\n"
        "class Orders {\n"
        "    void hits(Connection connection, EntityManager manager) throws SQLException {\n"
        '        connection.prepareStatement("INSERT INTO orders (id) VALUES (?)");\n'
        '        connection.createStatement().executeUpdate("DELETE FROM orders");\n'
        '        manager.createNativeQuery("""\n'
        "            SELECT id FROM orders\n"
        '            """);\n'
        "    }\n"
        "\n"
        "    void clean(Connection connection) throws SQLException {\n"
        "        connection.prepareStatement(Queries.INSERT_ORDER);\n"
        '        logger.info("select a file");\n'
        "    }\n"
        "}\n"
    ),
    "Orders.kt": (
        "interface OrderRepository : JpaRepository<Order, Long> {\n"
        '    @Query("SELECT o FROM Order o WHERE o.paid = false")\n'
        "    fun unpaid(): List<Order>\n"
        "}\n"
        "\n"
        "class Orders(private val connection: Connection) {\n"
        "    fun hits() {\n"
        '        connection.prepareStatement("INSERT INTO orders (id) VALUES (?)")\n'
        '        connection.createStatement().executeUpdate("""\n'
        "            delete from orders\n"
        '        """)\n'
        "    }\n"
        "\n"
        "    fun clean() {\n"
        "        connection.prepareStatement(Queries.INSERT_ORDER)\n"
        '        logger.info("select a file")\n'
        "    }\n"
        "}\n"
    ),
    "db.php": (
        "<?php\n"
        '$pdo->query("SELECT id FROM orders");\n'
        "$pdo->prepare('insert into orders (id) values (?)');\n"
        '$pdo->exec("DELETE FROM orders WHERE id = $id");\n'
        "\n"
        "$pdo->prepare(file_get_contents('queries/insert_order.sql'));\n"
        "$logger->info('select a file');\n"
        "$pdo->query($statement);\n"
    ),
    "queries/insert_order.sql": "INSERT INTO orders (id) VALUES ($1);\n",
}
HITS = {
    "lib.rs": [2, 3, 4, 5, 8, 9],
    "app.py": [3, 4, 7, 8, 9],
    "db.js": [1, 2, 4, 5],
    "db.ts": [1],
    "view.tsx": [1],
    "db.go": [4, 5, 7],
    "Orders.java": [2, 5, 14, 15, 16],
    "Orders.kt": [2, 8, 9],
    "db.php": [2, 3, 4],
}


def test_a_statement_handed_to_a_database_call_is_found_and_a_file_or_builder_is_not(target):
    for name, text in FIXTURES.items():
        target.write(name, text)
    target.commit()
    found = set(findings_of_rule(target.check("--all", "--rule", RULE, "--json"), RULE))
    assert found == {(name, line) for name, lines in HITS.items() for line in lines}


def test_a_nocheck_above_the_call_silences_exactly_that_call(target):
    target.write(
        "probe.py",
        "# nocheck: clean.inline-sql -- one-off health probe\n"
        'cursor.execute("SELECT 1")\n'
        'cursor.execute("SELECT 2")\n'
        "# nocheck: clean.inline-sql -- vendored migration\n"
        "cursor.executemany('''\n"
        "    insert into orders (id) values (%s)''', rows)\n",
    )
    target.commit()
    assert findings_of_rule(target.check("--all", "--rule", RULE, "--json"), RULE) == [("probe.py", 3)]


def test_staged_reports_only_the_added_call(target):
    target.write("store.py", 'cursor.execute("SELECT 1")\n')
    target.commit()
    target.write("store.py", 'cursor.execute("SELECT 1")\ncursor.execute("DELETE FROM orders")\n')
    target.stage()
    assert findings_of_rule(target.check("--staged", "--rule", RULE, "--json"), RULE) == [("store.py", 2)]
