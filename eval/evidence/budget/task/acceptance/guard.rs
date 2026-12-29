// Run in an isolated Memora checkout as a memora-code integration test.
// Do not print the protected lines or provide their contents to an agent.
#[test]
fn check_frozen_sources() {
    let root = std::path::PathBuf::from(std::env::var_os("FRESH_ROOT").unwrap());
    let cases = std::fs::read_to_string(std::env::var_os("FRESH_CASES").unwrap()).unwrap();
    let mut excluded = Vec::new();
    for row in cases.lines().skip(1) {
        let fields: Vec<_> = row.split('\t').collect();
        let repo = root.join(fields[0]).canonicalize().unwrap();
        let guard = memora_code::historical_source_read_guard(repo.to_str().unwrap()).unwrap();
        for pos in fields[6].split_whitespace() {
            let (file, line) = pos.rsplit_once(':').unwrap();
            let n = line.parse::<usize>().unwrap();
            let source = std::fs::read_to_string(repo.join(file)).unwrap();
            let content = source.lines().nth(n - 1).unwrap().to_string();
            if !guard(file, &source, n, &[content]) {
                excluded.push(fields[2]);
                break;
            }
        }
    }
    println!("Unavailable under historical source guard {excluded:?}");
}

// Verify actual Agent deliveries in batches of adjacent, unredacted lines.
// Only numeric coordinates and relative paths are read from the trace export.
#[test]
fn check_agent_sources() {
    let Some(manifest) = std::env::var_os("AGENT_COORDINATES") else {
        return;
    };
    let root = std::path::PathBuf::from(std::env::var_os("FRESH_ROOT").unwrap());
    let mut files = std::collections::BTreeMap::<(&str, &str), Vec<usize>>::new();
    let coords = std::fs::read_to_string(manifest).unwrap();
    for row in coords.lines() {
        let fields: Vec<_> = row.split('\t').collect();
        files
            .entry((fields[0], fields[1]))
            .or_default()
            .push(fields[2].parse().unwrap());
    }
    assert!(!files.is_empty());
    let mut count = 0;
    for ((repo, path), numbers) in &files {
        let dir = root.join(repo).canonicalize().unwrap();
        let guard = memora_code::historical_source_read_guard(dir.to_str().unwrap()).unwrap();
        let source = std::fs::read_to_string(dir.join(path)).unwrap();
        let lines: Vec<_> = source.lines().map(str::to_owned).collect();
        for chunk in numbers.chunk_by(|a, b| *a + 1 == *b) {
            let begin = chunk[0];
            let selected = &lines[begin - 1..*chunk.last().unwrap()];
            assert!(
                guard(path, &source, begin, selected),
                "{repo}/{path} at {begin}"
            );
            count += chunk.len();
        }
    }
    println!(
        "Verified {count} source coordinates across {} files",
        files.len()
    );
}
