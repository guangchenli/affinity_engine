module mac(input [3:0] A, input [3:0] B, input [9:0] C, output [10:0] R);
  assign R = A*B + C;
endmodule
