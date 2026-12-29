// Run in an isolated Memora checkout as a memora-code integration test.
// Do not print the protected lines or provide their contents to an agent.
#[test]
fn check_frozen_sources() {
    let root = std::path::PathBuf::from(std::env::var_os("FRESH_ROOT").unwrap());
    let cases = std::fs::read_to_string(std::env::var_os("FRESH_CASES").unwrap()).unwrap();
    let mut excluded = Vec::new();
    for row in cases.lines().skip(1) {
        let fields: Vec<_> = row.split('\t').collect();
        let repo = root.join(fields[0]);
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
