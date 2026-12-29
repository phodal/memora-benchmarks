// Include as a temporary unit test inside navigation/credentials.rs.
// Emit decisions and syntax categories only. Never emit source text.
#[test]
fn httpx_boundaries() {
    use super::{admissible, historical_source_read_guard, redact_source, visible};
    let root = std::path::PathBuf::from(std::env::var_os("FRESH_ROOT").unwrap())
        .join("httpx")
        .canonicalize()
        .unwrap();
    let cases = std::fs::read_to_string(std::env::var_os("FRESH_CASES").unwrap()).unwrap();
    let target = root.to_str().unwrap();
    let paths = visible(target).unwrap();
    let guard = historical_source_read_guard(target).unwrap();
    let mut report = String::from(
        "id\tpath\tline\tvisible\tmapping_ok\tadmissible\tline_intact\treadable\tclassification\n",
    );
    for row in cases.lines().skip(1) {
        let f: Vec<_> = row.split('\t').collect();
        if f[0] != "httpx" {
            continue;
        }
        for pos in f[6].split_whitespace() {
            let (path, num) = pos.rsplit_once(':').unwrap();
            let n: usize = num.parse().unwrap();
            let src = std::fs::read_to_string(root.join(path)).unwrap();
            let line = src.lines().nth(n - 1).unwrap();
            let read = guard(path, &src, n, &[line.to_owned()]);
            let vis = paths.contains(path);
            let map = safe_mapping(&src);
            let safe = admissible(path, &src);
            let intact = redact_source(&src).lines().nth(n - 1) == Some(line);
            assert_eq!(read, vis && map && safe && intact);
            let class = if safe {
                "admitted"
            } else {
                let mut parser = tree_sitter::Parser::new();
                parser
                    .set_language(&tree_sitter_python::LANGUAGE.into())
                    .unwrap();
                let tree = parser.parse(&src, None).unwrap();
                let root = tree.root_node();
                let lower = src.to_ascii_lowercase();
                if root.has_error() {
                    "parse_failure"
                } else if !map {
                    "mapping"
                } else if !safe_bindings(root, &lower, false) {
                    "unverified_binding"
                } else if memora_storage::CREDENTIAL_KEYS.iter().any(|key| {
                    lower.match_indices(key).any(|(offset, _)| {
                        let rest = lower[offset + key.len()..].trim_start_matches([' ', '\t']);
                        rest.starts_with('=')
                            && !rest.starts_with("==")
                            && root
                                .named_descendant_for_byte_range(offset, src.len() - rest.len() + 1)
                                .is_some_and(|s| {
                                    s.kind() == "string" || s.kind() == "string_content"
                                })
                    })
                }) {
                    "literal_assignment_marker"
                } else {
                    "other_unverified_marker"
                }
            };
            report.push_str(&format!(
                "{}\t{path}\t{n}\t{vis}\t{map}\t{safe}\t{intact}\t{read}\t{class}\n",
                f[2]
            ));
        }
    }
    assert!(report.lines().count() > 1);
    std::fs::write(std::env::var_os("HTTPX_REPORT").unwrap(), report).unwrap();
}
