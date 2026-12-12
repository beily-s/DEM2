use epic_mickey_lib_rs::file_manipulator::EndianType;
use epic_mickey_lib_rs::sequence_file::SequenceFile;
use std::env;
use std::fs;
use std::io::{self, Write};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::{Path, PathBuf};

fn collect_bsq(root: &Path, files: &mut Vec<PathBuf>) -> io::Result<()> {
    for entry in fs::read_dir(root)? {
        let path = entry?.path();
        if path.is_dir() {
            collect_bsq(&path, files)?;
        } else if path.extension().and_then(|x| x.to_str()).map(|x| x.eq_ignore_ascii_case("bsq")).unwrap_or(false) {
            files.push(path);
        }
    }
    Ok(())
}

fn csv_cell(value: &str) -> String {
    format!("\"{}\"", value.replace('"', "\"\"").replace('\r', " ").replace('\n', " "))
}

fn panic_message(payload: &(dyn std::any::Any + Send)) -> String {
    if let Some(message) = payload.downcast_ref::<String>() {
        message.clone()
    } else if let Some(message) = payload.downcast_ref::<&str>() {
        (*message).to_string()
    } else {
        "parser panicked with a non-string payload".to_string()
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // A malformed binary must become a per-file failure, not abort the full batch.
    std::panic::set_hook(Box::new(|_| {}));

    let args: Vec<String> = env::args().collect();
    if args.len() != 4 {
        eprintln!("Usage: dem2-bsq-export <input-root> <output-root> <report.csv>");
        std::process::exit(2);
    }

    let input_root = PathBuf::from(&args[1]);
    let output_root = PathBuf::from(&args[2]);
    let report_path = PathBuf::from(&args[3]);
    fs::create_dir_all(&output_root)?;
    if let Some(parent) = report_path.parent() {
        fs::create_dir_all(parent)?;
    }

    let mut files = Vec::new();
    collect_bsq(&input_root, &mut files)?;
    files.sort();

    let mut report = fs::File::create(&report_path)?;
    writeln!(report, "source_path,sequence_version,sequence_name,character,area,event_count,output_path,output_size,roundtrip_status,status,error")?;

    let mut parsed_count = 0usize;
    let mut failed_count = 0usize;

    for (index, source_path) in files.iter().enumerate() {
        let relative = source_path.strip_prefix(&input_root)?.to_string_lossy().replace('\\', "/");
        let data = match fs::read(source_path) {
            Ok(data) => data,
            Err(error) => {
                failed_count += 1;
                writeln!(report, "{},,,,,,,,,READ_ERROR,{}", csv_cell(&relative), csv_cell(&error.to_string()))?;
                continue;
            }
        };

        let endian = if data.first().copied().unwrap_or(1) == 0 {
            EndianType::BIG
        } else {
            EndianType::LITTLE
        };

        let parsed = catch_unwind(AssertUnwindSafe(|| SequenceFile::from_binary_detect_endian(&data)));
        match parsed {
            Ok(Ok(sequence_file)) => {
                parsed_count += 1;
                let debug_text = format!("{:#?}", sequence_file);

                let (roundtrip_status, roundtrip_error) =
                    match catch_unwind(AssertUnwindSafe(|| {
                        let rebuilt = sequence_file.to_binary(endian);
                        SequenceFile::from_binary(&rebuilt, endian)
                    })) {
                        Ok(Ok(reparsed)) => {
                            if format!("{:#?}", reparsed) == debug_text {
                                ("ROUNDTRIP_REPARSE_OK".to_string(), String::new())
                            } else {
                                ("ROUNDTRIP_REPARSE_MISMATCH".to_string(), "reparsed structure differs from original parse".to_string())
                            }
                        }
                        Ok(Err(error)) => ("ROUNDTRIP_REPARSE_FAILED".to_string(), error.to_string()),
                        Err(payload) => ("ROUNDTRIP_REPARSE_PANIC".to_string(), panic_message(payload.as_ref())),
                    };

                let output_relative = format!("{}.txt", relative);
                let output_path = output_root.join(&output_relative);
                if let Some(parent) = output_path.parent() {
                    fs::create_dir_all(parent)?;
                }

                let header = format!(
                    "DEM2 / Epic Mickey 2 - BSQ readable parser export\nSource: {}\nParser revision: 7171e1cf646393a7a92635f0aaf17b479b15e9ac\nRound-trip check: {}\n\n",
                    relative, roundtrip_status
                );
                let mut output = fs::File::create(&output_path)?;
                output.write_all(header.as_bytes())?;
                output.write_all(debug_text.as_bytes())?;

                let status = if roundtrip_status == "ROUNDTRIP_REPARSE_OK" {
                    "PARSED_ROUNDTRIP_OK"
                } else {
                    "PARSED_ROUNDTRIP_REVIEW"
                };

                writeln!(
                    report,
                    "{},{},{},{},{},{},{},{},{},{},{}",
                    csv_cell(&relative),
                    sequence_file.version,
                    csv_cell(&sequence_file.sequence.name),
                    csv_cell(&sequence_file.sequence.character),
                    csv_cell(&sequence_file.sequence.area),
                    sequence_file.sequence.events.len(),
                    csv_cell(&output_relative),
                    fs::metadata(&output_path)?.len(),
                    csv_cell(&roundtrip_status),
                    status,
                    csv_cell(&roundtrip_error)
                )?;
            }
            Ok(Err(error)) => {
                failed_count += 1;
                writeln!(report, "{},,,,,,,,,PARSE_ERROR,{}", csv_cell(&relative), csv_cell(&error.to_string()))?;
            }
            Err(payload) => {
                failed_count += 1;
                writeln!(report, "{},,,,,,,,,PARSE_PANIC,{}", csv_cell(&relative), csv_cell(&panic_message(payload.as_ref())))?;
            }
        }

        if (index + 1) % 100 == 0 {
            println!("Processed {}/{} BSQ files (parsed {}, failed {})", index + 1, files.len(), parsed_count, failed_count);
        }
    }

    report.flush()?;
    println!(
        "BSQ batch complete: {} files; {} parsed; {} failed",
        files.len(), parsed_count, failed_count
    );

    if files.is_empty() || parsed_count == 0 {
        return Err("No BSQ files were parsed successfully; no export milestone is valid.".into());
    }

    Ok(())
}
