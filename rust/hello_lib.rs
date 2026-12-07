/// Returns the greeting printed by //rust:hello.
pub fn greeting() -> String {
    String::from("Hello from Rust + Bazel!")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn greeting_matches() {
        assert_eq!(greeting(), "Hello from Rust + Bazel!");
    }
}
