require 'json'
require 'open3'
require 'time'
require 'timeout'

module MacAudit
  def self.capture(*args, seconds: 30)
    output = error = ''
    status = nil
    Open3.popen3(*args) do |stdin, stdout, stderr, waiter|
      stdin.close
      readers = [Thread.new { stdout.read }, Thread.new { stderr.read }]
      begin
        Timeout.timeout(seconds) { status = waiter.value }
      rescue Timeout::Error
        # Terminate only the diagnostic subprocess we created, never a target app.
        begin
          Process.kill('TERM', waiter.pid)
          Timeout.timeout(2) { waiter.value }
        rescue Timeout::Error
          Process.kill('KILL', waiter.pid)
          waiter.value
        rescue Errno::ESRCH
        end
        status = nil
      ensure
        output, error = readers.map(&:value)
      end
    end
    {output: output, error: error, exit_status: status&.exitstatus, timed_out: status.nil?}
  rescue Errno::ENOENT
    {output: '', error: 'command unavailable', exit_status: 127, timed_out: false}
  end

  def self.macos!
    abort 'This collector supports macOS only.' unless RUBY_PLATFORM.include?('darwin')
  end

  def self.vm_parse(text)
    match = text.match(/page size of (\d+) bytes/)
    raise ArgumentError, 'vm_stat page size missing' unless match
    counts = text.lines.filter_map do |line|
      m = line.match(/^([^:]+):\s+(\d+)\./)
      [m[1].delete('"'), m[2].to_i] if m
    end.to_h
    [match[1].to_i, counts]
  end

  def self.accounting(text, installed_bytes, reusable_pages = nil)
    page, counts = vm_parse(text)
    names = {
      active: 'Pages active', inactive: 'Pages inactive',
      speculative: 'Pages speculative', free: 'Pages free',
      wired: 'Pages wired down', compressor: 'Pages occupied by compressor',
      anonymous: 'Anonymous pages', file_backed: 'File-backed pages'
    }
    values = names.transform_values { |name| counts.fetch(name) }
    factor = page / (1024.0**3)
    used = values.values_at(:active, :inactive, :wired, :compressor).sum
    unused = values[:free] + values[:speculative]
    balance = values[:active] + values[:inactive] + values[:speculative] -
              values[:anonymous] - values[:file_backed]
    result = {
      page_bytes: page, counts: counts, queue_balance_pages: balance,
      gib: {
        installed: installed_bytes / (1024.0**3),
        top_used_estimate: used * factor, free_plus_speculative: unused * factor,
        residual: installed_bytes / (1024.0**3) - (used + unused) * factor,
        anonymous: values[:anonymous] * factor,
        file_backed_in_used_estimate: (values[:file_backed] - values[:speculative]) * factor,
        wired: values[:wired] * factor, compressor_physical: values[:compressor] * factor
      },
      warnings: []
    }
    result[:warnings] << 'Queue identity differs; do not claim an exact partition.' unless balance.zero?
    if reusable_pages
      result[:reusable_gib_separate_sample] = reusable_pages * factor
      if reusable_pages.between?(0, values[:anonymous])
        result[:anonymous_minus_reusable_gib_estimate] = (values[:anonymous] - reusable_pages) * factor
      else
        result[:warnings] << 'Reusable counter incompatible; do not subtract it from anonymous.'
      end
    end
    result
  end

  def self.mib(text)
    m = text.match(/\A([\d.]+)([BKMGT]?)\z/)
    return nil unless m
    m[1].to_f * {'B' => 1.0 / 1048576, '' => 1.0 / 1048576,
                'K' => 1.0 / 1024, 'M' => 1, 'G' => 1024, 'T' => 1048576}.fetch(m[2])
  end

  def self.top_rows(text)
    text.lines.filter_map do |line|
      f = line.strip.split(/\s+/, 4)
      next unless f.size == 4 && f[0].match?(/\A\d+\z/)
      mem = mib(f[1])
      next unless mem
      {pid: f[0].to_i, mem_mib: mem, cpu_percent: f[2].to_f, name: f[3]}
    end
  end

  def self.processes
    capture('/bin/ps', '-axo', 'pid=,ppid=,uid=,comm=')[:output].lines.filter_map do |line|
      f = line.strip.split(/\s+/, 4)
      [f[0].to_i, {parent: f[1].to_i, uid: f[2].to_i, executable: f[3]}] if f.size == 4
    end.to_h
  end
end
