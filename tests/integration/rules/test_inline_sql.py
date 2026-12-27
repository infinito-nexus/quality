from tests.integration.support import findings_of_rule

RULE = "clean.inline-sql"
PARTS = 2000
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
        "    sqlx::query(\n"
        '        "INSERT INTO orders (id, item)\n'
        '         VALUES ($1, $2)",\n'
        "    )\n"
        "    .bind(1);\n"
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
        'git.raw("update-ref", "refs/heads/main", commit)\n'
        'git.text("merge-base", "--all", main, head)\n'
        'cursor.execute("""select-- newest first\n'
        '    id from orders""")\n'
        'cursor.execute("DELETE\\nFROM orders")\n'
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
    "lib.rs": [2, 3, 4, 5, 8, 9, 10],
    "app.py": [3, 4, 7, 8, 9, 17, 19],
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


def found_in(target, fixtures):
    for name, text in fixtures.items():
        target.write(name, text)
    target.commit()
    return set(findings_of_rule(target.check("--all", "--rule", RULE, "--json"), RULE))


def test_an_escaped_whitespace_before_the_keyword_is_found_but_a_raw_string_is_not(target):
    fixtures = {
        "e.py": 'cursor.execute("\\nSELECT 1")\ncursor.execute(r"\\nSELECT 1")\ncursor.execute("\\nname")\n',
        "e.js": 'db.query("\\nSELECT 1");\ndb.query("\\nname");\n',
        "E.java": (
            "class E {\n"
            "    void f(Connection c) throws SQLException {\n"
            '        c.prepareStatement("\\tSELECT 1");\n'
            '        c.prepareStatement("\\tname");\n'
            "    }\n"
            "}\n"
        ),
        "e.go": "package db\n\nfunc f() {\n" '\tdb.Query("\\nSELECT 1")\n' "\tdb.Query(`\\nSELECT 1`)\n" "}\n",
    }
    assert found_in(target, fixtures) == {("e.py", 1), ("e.js", 1), ("E.java", 3), ("e.go", 4)}


def test_a_numeric_whitespace_escape_before_the_keyword_is_found_but_another_character_is_not(target):
    fixtures = {
        "n.py": (
            'cursor.execute("\\x20SELECT 1")\n'
            'cursor.execute("\\040SELECT 1")\n'
            'cursor.execute("\\u0009SELECT 1")\n'
            'cursor.execute("\\x41SELECT 1")\n'
            'cursor.execute(r"\\x20SELECT 1")\n'
        ),
        "n.js": 'db.query("\\x20SELECT 1");\ndb.query("\\u{20}SELECT 1");\ndb.query("\\x41SELECT 1");\n',
        "N.java": (
            "class N {\n"
            "    void f(Connection c) throws SQLException {\n"
            '        c.prepareStatement("\\u0020SELECT 1");\n'
            '        c.prepareStatement("\\40SELECT 1");\n'
            '        c.prepareStatement("\\u0041SELECT 1");\n'
            "    }\n"
            "}\n"
        ),
        "n.go": (
            "package db\n\nfunc f() {\n"
            '\tdb.Query("\\x20SELECT 1")\n'
            '\tdb.Query("\\U00000020SELECT 1")\n'
            "\tdb.Query(`\\x20SELECT 1`)\n"
            "}\n"
        ),
    }
    assert found_in(target, fixtures) == {
        ("n.py", 1),
        ("n.py", 2),
        ("n.py", 3),
        ("n.js", 1),
        ("n.js", 2),
        ("N.java", 3),
        ("N.java", 4),
        ("n.go", 4),
        ("n.go", 5),
    }


def test_an_explicit_literal_concatenation_is_found_and_one_without_a_leading_statement_is_not(target):
    fixtures = {
        "c.py": 'cursor.execute("SELECT " + "id " + "1")\ncursor.execute("id " + "SELECT")\n',
        "c.go": 'package db\n\nfunc f() {\n\tdb.Query("SELECT " + "1")\n\tdb.Query("id " + "SELECT")\n}\n',
        "C.java": (
            "class C {\n"
            "    void f(Connection c) throws SQLException {\n"
            '        c.execute("SELECT " + "1");\n'
            '        c.execute("id " + "SELECT");\n'
            "    }\n"
            "}\n"
        ),
        "C.kt": 'fun f() {\n    c.execute("SELECT " + "1")\n    c.execute("id " + "SELECT")\n}\n',
        "c.php": '<?php\n$p->query("SELECT " . "1");\n$p->query("id " . "SELECT");\n',
    }
    assert found_in(target, fixtures) == {("c.py", 1), ("c.go", 4), ("C.java", 3), ("C.kt", 2), ("c.php", 2)}


def test_a_python_query_keyword_argument_is_found_and_an_unrelated_keyword_is_not(target):
    fixtures = {
        "k.py": (
            'cursor.execute(sql="SELECT 1")\n'
            'cursor.execute(query="SELECT 1")\n'
            'cursor.execute(statement, params="SELECT 1")\n'
        ),
    }
    assert found_in(target, fixtures) == {("k.py", 1), ("k.py", 2)}


def test_a_javascript_concatenation_of_more_than_two_parts_is_found(target):
    fixtures = {"n.js": 'db.query("SELECT " + "id " + "FROM orders");\ndb.query("id " + "FROM orders" + where);\n'}
    assert found_in(target, fixtures) == {("n.js", 1)}


def test_a_comment_between_the_parts_of_a_javascript_concatenation_is_no_part(target):
    source = (
        'db.query("count=" + /* note */ "SELECT 1" * 2);\n'
        'db.query("count=" /* one */ + /* two */ "SELECT 1" * 2);\n'
        'db.query("SELECT id " + /* note */ "FROM orders");\n'
        'db.query("SELECT id " /* note */ + "FROM " + "orders");\n'
    )
    paths = ["n.js", "n.ts", "n.tsx"]
    assert found_in(target, dict.fromkeys(paths, source)) == {(path, line) for path in paths for line in (3, 4)}


def test_a_statement_joined_from_thousands_of_parts_is_judged(target):
    plus = '"select 1"' + ' + "x"' * PARTS
    fixtures = {
        "app.py": f"cursor.execute({plus})\n",
        "db.js": f"db.query({plus});\n",
        "db.go": f"package db\nfunc hits() {{ db.Query({plus}) }}\n",
        "Db.java": f"class Db {{\nvoid hits() {{ db.prepareStatement({plus}); }} }}\n",
        "Db.kt": f"fun hits() {{\ndb.prepareStatement({plus}) }}\n",
        "db.php": f"<?php\n$db->query({plus.replace('+', '.')});\n",
    }
    assert found_in(target, fixtures) == {("app.py", 1), ("db.js", 1), ("db.go", 2), ("Db.java", 2), ("Db.kt", 2), ("db.php", 2)}


def test_a_go_bound_value_is_not_a_statement_but_the_query_position_is(target):
    fixtures = {
        "b.go": (
            "package db\n"
            "\n"
            "func f(ctx context.Context, db *sql.DB) {\n"
            '\tdb.Exec(q, "SELECT 1")\n'
            '\tdb.ExecContext(ctx, "SELECT 1")\n'
            '\tdb.QueryContext(ctx, q, "SELECT 1")\n'
            '\tdb.Exec("SELECT 1", 1)\n'
            "}\n"
        ),
    }
    assert found_in(target, fixtures) == {("b.go", 5), ("b.go", 7)}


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
