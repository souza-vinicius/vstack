require_relative 'common'
require_relative 'startup_inventory'

checks = 0
check = lambda do |condition, label|
  raise "FAILED: #{label}" unless condition
  checks += 1
  puts "PASS: #{label}"
end
fixture = <<~VM
  Mach Virtual Memory Statistics: (page size of 16384 bytes)
  Pages free: 100.
  Pages active: 200.
  Pages inactive: 300.
  Pages speculative: 50.
  Pages wired down: 80.
  Pages occupied by compressor: 20.
  Pages stored in compressor: 90.
  File-backed pages: 250.
  Anonymous pages: 300.
  Pages purgeable: 15.
VM
r = MacAudit.accounting(fixture, 800 * 16384, 40)
scale = 16384.0 / (1024**3)
check.call(r[:queue_balance_pages] == 0, 'Queue identity')
check.call((r[:gib][:top_used_estimate] - 600 * scale).abs < 1e-12, 'Top used excludes speculative')
check.call((r[:gib][:residual] - 50 * scale).abs < 1e-12, 'Unattributed residual remains explicit')
check.call(r[:gib][:compressor_physical] == 20 * scale, 'Do not charge logical compressed size as physical RAM')
check.call(r[:gib][:file_backed_in_used_estimate] == 200 * scale, 'File-backed subtracts speculative once')
check.call(r[:anonymous_minus_reusable_gib_estimate] == 260 * scale, 'Reusable remains a separate estimate')
r4 = MacAudit.accounting(fixture.sub('16384', '4096'), 800 * 4096)
check.call(r4[:gib][:top_used_estimate] == r[:gib][:top_used_estimate] / 4, 'Do not assume Apple Silicon page size')
bad = MacAudit.accounting(fixture, 800 * 16384, 999)
check.call(!bad.key?(:anonymous_minus_reusable_gib_estimate), 'Do not force invalid reusable subtraction')
begin
  MacAudit.vm_parse('unsupported output')
  raise 'Expected parse failure'
rescue ArgumentError
  check.call(true, 'Unsupported vm_stat fails explicitly')
end
rows = MacAudit.top_rows("PID MEM CPU COMMAND\n12 1.5G 22.3 Example App\n13 500K 0.0 Helper\n")
check.call(rows.size == 2 && rows[0][:mem_mib] == 1536 && rows[1][:mem_mib] == 500.0 / 1024, 'Parse units and process names with spaces')
projected = StartupAudit.project({'Label' => 'test', 'ProgramArguments' => ['/bin/test', '--token', 'SECRET'],
                                 'EnvironmentVariables' => {'TOKEN' => 'SECRET'}, 'RunAtLoad' => true})
check.call(!JSON.generate(projected).include?('SECRET'), 'Startup projection omits secrets')
check.call(projected['Executable'] == '/bin/test', 'Keep executable identity only')
btm = StartupAudit.btm_fields("Records for UID 501\nName: Example\nURL: https://example.invalid/?token=SECRET\nDisposition: [enabled, disallowed]\n")
check.call(btm.include?('Records for UID 501') && !btm.join.include?('SECRET'), 'Keep BTM domain, omit network URL')
missing = MacAudit.capture('/nonexistent/collector-test-command')
check.call(missing[:exit_status] == 127, 'Missing command does not produce a false successful result')
timeout = MacAudit.capture('/bin/sleep', '2', seconds: 0.05)
check.call(timeout[:timed_out], 'Bound long-running diagnostic subprocesses')
observed = <<~VM
  Mach Virtual Memory Statistics: (page size of 16384 bytes)
  Pages free: 29623.
  Pages active: 765726.
  Pages inactive: 686609.
  Pages speculative: 254871.
  Pages wired down: 168910.
  Pages occupied by compressor: 134707.
  File-backed pages: 819593.
  Anonymous pages: 887613.
VM
real = MacAudit.accounting(observed, 32 * 1024**3, 250202)
parts = real[:gib].values_at(:anonymous, :file_backed_in_used_estimate, :wired, :compressor_physical).sum
check.call((parts - real[:gib][:top_used_estimate]).abs < 1e-9, 'Observed case closes without double-counting file cache')
check.call((real[:gib][:top_used_estimate] - 26.794).abs < 0.001, 'Observed 26.8 GiB used regression')
inconsistent = fixture.sub('Anonymous pages: 300.', 'Anonymous pages: 301.')
check.call(!MacAudit.accounting(inconsistent, 800 * 16384)[:warnings].empty?, 'Do not hide inconsistent counters')
puts "#{checks} checks passed."
