require_relative 'common'

if ARGV.include?('--help')
  puts 'Usage: ruby memory_snapshot.rb (read-only, JSON on stdout, no output files)'
  exit
end
MacAudit.macos!
started = Time.now.iso8601
vm = MacAudit.capture('/usr/bin/vm_stat')
installed = MacAudit.capture('/usr/sbin/sysctl', '-n', 'hw.memsize')
reusable = MacAudit.capture('/usr/sbin/sysctl', '-n', 'vm.page_reusable_count')
abort 'Unable to read memory counters.' unless vm[:exit_status] == 0 && installed[:exit_status] == 0
memory = MacAudit.accounting(vm[:output], Integer(installed[:output]),
                            reusable[:exit_status] == 0 ? Integer(reusable[:output]) : nil)
processes = MacAudit.processes
top = MacAudit.capture('/usr/bin/top', '-l', '2', '-s', '2', '-n', '1000',
                      '-stats', 'pid,mem,cpu,command', seconds: 45)
samples = top[:output].split(/(?=^Processes:)/).select { |part| part.start_with?('Processes:') }
rows = MacAudit.top_rows(samples.last || '').map do |r|
  p = processes[r[:pid]]
  r.merge(p || {}).merge(
    family: p && p[:executable][%r{/([^/]+\.app)/}, 1] || r[:name],
    attribution: p ? 'PID matched to earlier ps sample; verify before acting' : 'process path unavailable'
  )
end
groups = rows.group_by { |r| r[:family] }.map do |name, rs|
  {family: name, processes: rs.size, mem_mib_sum: rs.sum { |r| r[:mem_mib] },
   cpu_percent_sum: rs.sum { |r| r[:cpu_percent] }}
end.sort_by { |g| -g[:mem_mib_sum] }
puts JSON.pretty_generate({
  started_at: started, finished_at: Time.now.iso8601,
  os: MacAudit.capture('/usr/bin/sw_vers')[:output].strip,
  pressure_and_swap: MacAudit.capture('/usr/sbin/sysctl', 'vm.swapusage',
                                    'kern.memorystatus_vm_pressure_level'),
  memory: memory, top_status: top.reject { |k, _| k == :output },
  sample_headers: samples.map { |s| s.lines.select { |l| l.match?(/^(Processes:|PhysMem:|CPU usage:|VM:|20\d\d\/)/) } },
  groups: groups, processes: rows.sort_by { |r| -r[:mem_mib] },
  caveats: ['Process MEM sums are not unique resident RAM.',
            'Anonymous backend processes require parent/cwd attribution; family is only a heuristic.',
            'Counters and process samples are sequential, not atomic. No configuration changed.']
})
